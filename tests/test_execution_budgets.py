from __future__ import annotations

from conftest import runner_operation
import json
import os
import re
import select
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import yaml

from conftest import (
    FakeCodex, InstalledCommands, current_definition, initial_definition, run_process, wait_for_file,
)
from graphtraj.execution.execution_budget import execution_budget_monitor
from runner_fixtures import configure_harness, engineer_probe
from test_session_alias_control import _register_ready_task


def _budget_body(
    *,
    total: float,
    correction_rounds: int = 1,
    delivery_state_sessions: int = 1,
    revision_reason: str | None = None,
) -> str:
    revision = "" if revision_reason is None else "  revision_reason: " + revision_reason + "\n"
    return """---
difficulty: high
difficulty_reason: Runtime work crosses the Team boundary
execution_budget:
  engineer_tier: senior
  tier_reason: Runtime behavior needs cross-module validation
  estimated_minutes:
    implementation: 35
    validation: 15
    review: 10
    total: {total}
  planned_sessions:
    team_leader: 1
    engineer: 1
    standards_reviewer: 1
    spec_reviewer: 1
    delivery_state: {delivery_state_sessions}
  correction_rounds: {correction_rounds}
  estimation_note: The controlled Runtime holds the Engineer Session open
  on_exceed: Notify the caller and preserve the running Session
{revision}---

Deliver the accepted Runtime behavior.
""".format(
        total=total,
        correction_rounds=correction_rounds,
        delivery_state_sessions=delivery_state_sessions,
        revision=revision,
    )


def _notices(path: Path) -> list[dict[str, object]]:
    return _stderr_notices(path.read_text(encoding="utf-8"))


def _parent_received_notices(
    harness: Path, task: str, alias: str, keys: list[str], timeout: float = 10,
) -> list[dict[str, object]]:
    """Return the budget events the timed Session ``alias`` delivered to its parent.

    Since 3a6f351 only the Session that observed a threshold delivers its
    notice, natively to its own direct parent; a CLI caller's stream receives
    none. Each key must have a ``received`` record in that Session's
    parent-notices with its recorded parent, and be retained as delivered by
    that observer. Events are returned in delivery order.
    """
    session = harness / ".graphtraj/runner/sessions" / alias
    usage_file = harness / ".graphtraj/state/tasks" / task / "execution-budget.yml"
    deadline = time.monotonic() + timeout
    while True:
        records = [
            json.loads(line) for line in
            (session / "parent-notices.jsonl").read_text(encoding="utf-8").splitlines()
        ] if (session / "parent-notices.jsonl").is_file() else []
        received = [
            record for record in records
            if record["delivery"] == "received"
            and record["identity"].get("type") == "execution-budget-exceeded"
        ]
        usage = {
            notice["key"]: notice for notice in
            yaml.safe_load(usage_file.read_text(encoding="utf-8"))["parent_notices"]
        }
        if ([record["identity"]["key"] for record in received] == keys
                and all(usage[key]["delivered"] for key in keys)) or time.monotonic() >= deadline:
            break
        time.sleep(0.02)
    assert [record["identity"]["key"] for record in received] == keys, records
    parent = yaml.safe_load((session / "mapping.yml").read_text(encoding="utf-8"))["parent"]
    events = []
    for record in received:
        notice = usage[record["identity"]["key"]]
        assert notice["observer"] == alias and notice["delivered"] is True, notice
        assert record["parent"] == parent
        assert json.loads(record["notice"]) == {
            "source": "graphtraj", "alias": alias,
            "event": "execution-budget-exceeded", "message": notice["message"],
        }
        events.append(notice["event"])
    return events


def _observed_deliveries(
    harness: Path, task: str, member: str, keys: list[str], *, held: frozenset[str] = frozenset(),
    timeout: float = 10,
) -> dict[str, str]:
    """Wait until each budget notice is handled by the Session that observed it.

    The timed Session that first observes a threshold delivers it (3a6f351):
    ``member`` natively to its direct parent, a root without a parent to its
    caller channel. A key in ``held`` that ``member`` observed stays held for
    its stopped parent (372 U1). Returns each key's observer.
    """
    session = harness / ".graphtraj/runner/sessions" / member
    root = yaml.safe_load((session / "mapping.yml").read_text(encoding="utf-8"))["parent"]
    usage_file = harness / ".graphtraj/state/tasks" / task / "execution-budget.yml"

    def handled(notice: dict, received: set[str]) -> bool:
        if notice["observer"] == root:
            return notice.get("channel_written", False) and not notice["delivered"]
        if notice["key"] in held:
            return not notice["delivered"] and notice["key"] not in received
        return notice["delivered"] and notice["key"] in received

    deadline = time.monotonic() + timeout
    while True:
        records = [
            json.loads(line) for line in
            (session / "parent-notices.jsonl").read_text(encoding="utf-8").splitlines()
        ] if (session / "parent-notices.jsonl").is_file() else []
        received = {
            record["identity"]["key"] for record in records
            if record["delivery"] == "received"
            and record["identity"].get("type") == "execution-budget-exceeded"
            and record["parent"] == root
        }
        notices = yaml.safe_load(usage_file.read_text(encoding="utf-8"))["parent_notices"]
        done = ([notice["key"] for notice in notices] == keys
                and all(notice["observer"] in {member, root} and handled(notice, received)
                        for notice in notices))
        if done or time.monotonic() >= deadline:
            break
        time.sleep(0.02)
    assert done, (notices, records)
    return {notice["key"]: notice["observer"] for notice in notices}


def _retained_root_notices(
    harness: Path, task: str, alias: str, keys: list[str], timeout: float = 10,
) -> list[dict[str, object]]:
    """Return the budget events a root Session without a parent observed and retained.

    ``send`` returns after its ownership ACK and the resumed Worker does not
    inherit the caller's channel (5066353); later events go to the recorded
    parent. A root with no parent or Main keeps them in the Task's budget
    record, observed by that root (3a6f351), neither delivered nor written.
    """
    usage_file = harness / ".graphtraj/state/tasks" / task / "execution-budget.yml"
    deadline = time.monotonic() + timeout
    while True:
        notices = yaml.safe_load(usage_file.read_text(encoding="utf-8"))["parent_notices"]
        if [notice["key"] for notice in notices] == keys or time.monotonic() >= deadline:
            break
        time.sleep(0.02)
    assert [notice["key"] for notice in notices] == keys, notices
    for notice in notices:
        assert notice["observer"] == alias, notice
        assert notice["delivered"] is False and not notice.get("channel_written", False), notice
    assert not (harness / ".graphtraj/runner/sessions" / alias / "parent-notices.jsonl").is_file() or not any(
        json.loads(line)["identity"].get("type") == "execution-budget-exceeded"
        for line in (harness / ".graphtraj/runner/sessions" / alias / "parent-notices.jsonl")
        .read_text(encoding="utf-8").splitlines()
    )
    return [notice["event"] for notice in notices]


def _role_inputs(log_file: Path, role: str) -> list[str]:
    """Return each native input the controlled Runtime received for ``role``."""
    return [
        json.loads(line)["stdin"]
        for line in log_file.read_text(encoding="utf-8").splitlines()
        if json.loads(line).get("role") == role and "stdin" in json.loads(line)
    ]


def _stderr_notices(output: str) -> list[dict[str, object]]:
    notices = []
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "execution-budget-exceeded":
            notices.append(event)
    return notices


def test_installed_runner_notifies_its_nested_caller_before_the_worker_finishes(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    harness, _, _, environment = configure_harness(
        installed_commands, temporary_git_repository, fake_codex, tmp_path
    )
    clock = tmp_path / "nested-caller-clock"
    clock.write_text(str(time.time()), encoding="utf-8")
    started = float(clock.read_text(encoding="utf-8"))
    controls = tmp_path / "nested-caller-controls"
    controls.mkdir()
    (controls / "sitecustomize.py").write_text(
        "import os\n"
        "from pathlib import Path\n"
        "try:\n"
        "    import graphtraj.execution.execution_budget as budget\n"
        "except ModuleNotFoundError:\n"
        "    pass\n"
        "else:\n"
        "    budget.time.time = lambda: float(Path(os.environ['BUDGET_CLOCK']).read_text())\n"
        "    budget.random.uniform = lambda lower, upper: lower\n",
        encoding="utf-8",
    )
    release = tmp_path / "release-engineer"
    environment = {
        **environment,
        "BUDGET_CLOCK": str(clock),
        "FAKE_CODEX_RELEASE_FILE": str(release),
        "PYTHONPATH": str(controls),
    }

    with engineer_probe(
        installed_commands,
        harness,
        fake_codex,
        environment,
        body=_budget_body(total=0.01),
    ) as (alias, _, probe_environment):
        clock.write_text(str(started + 0.0105 * 60), encoding="utf-8")
        # The Engineer observed the threshold, so its nested caller, the Team
        # Leader, receives the notice natively; the top-level CLI gets none.
        [notice] = _parent_received_notices(
            harness, "82-adapter-probe", alias, ["elapsed_minutes:0.01"],
        )
        assert notice["threshold"] == {"kind": "elapsed_minutes", "limit": 0.01}
        deadline = time.monotonic() + 10
        while True:
            received = [
                json.loads(text) for text in _role_inputs(fake_codex.log_file, "team-leader")
                if text.startswith("{") and json.loads(text)["event"] == "execution-budget-exceeded"
            ]
            if received or time.monotonic() >= deadline:
                break
            time.sleep(0.02)
        assert [(item["alias"], item["message"]) for item in received] == [(alias, notice["message"])]
        assert _notices(harness / "probe-output.log") == []
        assert notice["task"] == {
            "task_id": "82",
            "task_name": "adapter-probe",
        }
        assert notice["actual"]["elapsed_minutes"] >= 0.01

        # The event instant comes from the actual budget check and names its
        # timezone; elapsed duration stays a separate field.
        instant = datetime.fromisoformat(notice["occurred_at"])
        assert instant.utcoffset() is not None
        expected = datetime.fromtimestamp(started + 0.0105 * 60).astimezone()
        assert instant == expected.replace(microsecond=0)

        status = run_process(
            runner_operation(installed_commands, "status", alias),
            cwd=harness,
            env=probe_environment,
        )
        assert status.returncode == 0, status.stderr
        assert yaml.safe_load(status.stdout)["aliases"][0]["activity"] == "running"
        release.touch()


def test_installed_runner_delivers_sampled_stop_to_leader_before_engineer_stops(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    harness, _, _, environment = configure_harness(
        installed_commands, temporary_git_repository, fake_codex, tmp_path
    )
    clock = tmp_path / "budget-clock"
    clock.write_text(str(time.time()), encoding="utf-8")
    draws = tmp_path / "budget-draws"
    draws.write_text("0", encoding="utf-8")
    allowance_draws = tmp_path / "allowance-draws"
    allowance_draws.write_text("0", encoding="utf-8")
    controls = tmp_path / "budget-controls"
    controls.mkdir()
    (controls / "sitecustomize.py").write_text(
        "import os\n"
        "from pathlib import Path\n"
        "try:\n"
        "    import graphtraj.execution.execution_budget as budget\n"
        "except ModuleNotFoundError:\n"
        "    pass\n"
        "else:\n"
        "    budget.time.time = lambda: float(Path(os.environ['BUDGET_CLOCK']).read_text())\n"
        "    def allowance(lower, upper):\n"
        "        path = Path(os.environ['ALLOWANCE_DRAWS'])\n"
        "        path.write_text(str(int(path.read_text()) + 1))\n"
        "        return lower\n"
        "    budget.random.uniform = allowance\n"
        "    def draw():\n"
        "        path = Path(os.environ['BUDGET_DRAWS'])\n"
        "        index = int(path.read_text())\n"
        "        path.write_text(str(index + 1))\n"
        "        return (0.1, 0.9)[index]\n"
        "    budget.random.random = draw\n",
        encoding="utf-8",
    )
    release = tmp_path / "release-stopped-reports"
    environment = {
        **environment,
        "BUDGET_CLOCK": str(clock),
        "BUDGET_DRAWS": str(draws),
        "ALLOWANCE_DRAWS": str(allowance_draws),
        "FAKE_CODEX_CAPTURE_STDIN": "1",
        "FAKE_CODEX_RELEASE_FILE": str(release),
        "PYTHONPATH": str(controls),
    }

    with engineer_probe(
        installed_commands,
        harness,
        fake_codex,
        environment,
        body=_budget_body(total=0.01),
    ) as (alias, _, probe_environment):
        started = float(clock.read_text(encoding="utf-8"))
        usage_file = (
            harness
            / ".graphtraj/state/tasks/82-adapter-probe/execution-budget.yml"
        )
        # The Engineer observes each threshold and delivers it to its direct
        # parent, the Team Leader, while the Engineer still runs (3a6f351).
        clock.write_text(str(started + 0.61), encoding="utf-8")
        _parent_received_notices(harness, "82-adapter-probe", alias, ["elapsed_minutes:0.01"])
        assert draws.read_text(encoding="utf-8") == "0"
        clock.write_text(str(started + 0.67), encoding="utf-8")
        # The first notice started a Leader turn, so either timed Session may
        # observe the next threshold first; each delivers its own.
        _observed_deliveries(
            harness, "82-adapter-probe", alias,
            ["elapsed_minutes:0.01", "additional_allowance:0.001"],
        )
        assert draws.read_text(encoding="utf-8") == "0"
        clock.write_text(str(started + 120.67), encoding="utf-8")
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            usage = yaml.safe_load(usage_file.read_text(encoding="utf-8"))
            if usage["stopping_checks"] == 1:
                break
            time.sleep(0.02)
        assert usage["stopped"] is False
        assert draws.read_text(encoding="utf-8") == "1"
        clock.write_text(str(started + 240.67), encoding="utf-8")
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            usage = yaml.safe_load(usage_file.read_text(encoding="utf-8"))
            if usage["stopped"] and len(usage["parent_notices"]) == 3:
                break
            time.sleep(0.02)
        release.touch()
        assert usage["stopped"] is True
        assert usage["allowance_minutes"] == 0.001
        assert allowance_draws.read_text(encoding="utf-8") == "1"
        assert usage["stopping_checks"] == 2
        assert draws.read_text(encoding="utf-8") == "2"
        assert [notice["key"] for notice in usage["parent_notices"]] == [
            "elapsed_minutes:0.01",
            "additional_allowance:0.001",
            "stochastic_stop:4",
        ]
        assert usage["parent_notices"][2]["event"]["threshold"]["kind"] == "stochastic_stop"
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            status = run_process(
                runner_operation(installed_commands, "status", alias),
                cwd=harness,
                env=probe_environment,
            )
            if yaml.safe_load(status.stdout)["aliases"][0]["activity"] == "idle":
                break
            time.sleep(0.02)
        assert yaml.safe_load(status.stdout)["aliases"][0]["activity"] == "idle"
        execution_file = harness / ".graphtraj/runner/sessions" / alias / "execution.yml"
        # The stop also stopped the Team Leader, a Session of this Task. A
        # stop notice the Engineer observed is held for the Leader's
        # continuation instead of starting its turn (372 U1); one the root
        # Leader observed goes to its caller channel, resuming nobody.
        keys = ["elapsed_minutes:0.01", "additional_allowance:0.001", "stochastic_stop:4"]
        observers = _observed_deliveries(
            harness, "82-adapter-probe", alias, keys, held=frozenset({"stochastic_stop:4"}),
        )
        usage = yaml.safe_load(usage_file.read_text(encoding="utf-8"))
        assert [notice["threshold"]["kind"] for notice in _notices(harness / "probe-output.log")] == [
            notice["event"]["threshold"]["kind"] for notice in usage["parent_notices"]
            if observers[notice["key"]] != alias
        ]
        stop = usage["parent_notices"][2]
        if observers["stochastic_stop:4"] == alias:
            assert not any(stop["message"] in text
                           for text in _role_inputs(fake_codex.log_file, "team-leader"))
        (tmp_path / "observers.json").write_text(json.dumps(observers))

    # A confirmed stop remains terminal until the actual parent requests
    # report collection or continuation; no role-specific auto-resume runs.
    terminal = yaml.safe_load(execution_file.read_text(encoding="utf-8"))
    assert terminal["outcome"] == "interrupted"
    assert terminal["budget_stopped"] is True
    restarted = run_process(
        [*installed_commands.delivery, "--swarm-input", str(harness / "probe-batch.yml")],
        cwd=harness,
        env=probe_environment,
    )
    assert yaml.safe_load(restarted.stdout)["tasks"][0]["launch_status"] == "stopped"
    assert allowance_draws.read_text(encoding="utf-8") == "1"


def test_installed_runner_collects_reviews_already_running_at_sampled_stop(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    harness, _, _, environment = configure_harness(
        installed_commands, temporary_git_repository, fake_codex, tmp_path
    )
    _register_ready_task(
        installed_commands, harness, body=_budget_body(total=0.01)
    )
    clock = tmp_path / "review-budget-clock"
    clock.write_text(str(time.time()), encoding="utf-8")
    controls = tmp_path / "review-budget-controls"
    controls.mkdir()
    (controls / "sitecustomize.py").write_text(
        "import os\n"
        "from pathlib import Path\n"
        "try:\n"
        "    import graphtraj.execution.execution_budget as budget\n"
        "except ModuleNotFoundError:\n"
        "    pass\n"
        "else:\n"
        "    budget.time.time = lambda: float(Path(os.environ['BUDGET_CLOCK']).read_text())\n"
        "    budget.random.uniform = lambda lower, upper: lower\n"
        "    budget.random.random = lambda: 0.99\n",
        encoding="utf-8",
    )
    release = tmp_path / "release-running-reviews"
    batch = harness / "review-stop-batch.yml"
    batch.write_text(
        "tasks:\n"
        "  - task_id: \"76\"\n"
        "    task_name: session-alias-control\n"
        "    role: coding-team.team-leader\n",
        encoding="utf-8",
    )
    run_environment = {
        **environment,
        "BUDGET_CLOCK": str(clock),
        "FAKE_CODEX_APPEND_LOG": "1",
        "FAKE_CODEX_CAPTURE_STDIN": "1",
        "FAKE_CODEX_LIFECYCLE_ACTION": "complete-team-round",
        "FAKE_CODEX_REVIEW_RELEASE_FILE": str(release),
        "GRAPHTRAJ_AGENT_RUNNER": str(installed_commands.product),
        "PYTHONPATH": str(controls),
    }
    process = subprocess.Popen(
        [*installed_commands.delivery, "--swarm-input", str(batch)],
        cwd=harness,
        env=run_environment,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        deadline = time.monotonic() + 15
        reviewer_mappings = []
        while time.monotonic() < deadline:
            reviewer_mappings = [
                yaml.safe_load(path.read_text(encoding="utf-8"))
                for path in (harness / ".graphtraj/runner/sessions").glob(
                    "*/mapping.yml"
                )
                if yaml.safe_load(path.read_text(encoding="utf-8")).get("role")
                in {"standards-reviewer", "spec-reviewer"}
            ]
            if len(reviewer_mappings) == 2:
                break
            time.sleep(0.02)
        assert len(reviewer_mappings) == 2
        started = float(clock.read_text(encoding="utf-8"))
        clock.write_text(str(started + 121), encoding="utf-8")
        usage_file = (
            harness
            / ".graphtraj/state/tasks/76-session-alias-control/execution-budget.yml"
        )
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            usage = yaml.safe_load(usage_file.read_text(encoding="utf-8"))
            if usage["stopped"] and all(
                notice.get("channel_written", False) for notice in usage["parent_notices"]
            ):
                break
            time.sleep(0.02)
        assert usage["stopped"] is True
        release.touch()
        stdout, stderr = process.communicate(timeout=20)
    finally:
        release.touch()
        if process.poll() is None:
            process.terminate()
            process.wait()

    assert process.returncode == 1, stdout + stderr
    assert yaml.safe_load(stdout)["tasks"][0]["launch_status"] == "stopped"
    for mapping in reviewer_mappings:
        terminal = yaml.safe_load((harness / ".graphtraj/runner/sessions" /
                                   mapping["alias"] / "execution.yml").read_text())
        assert terminal["outcome"] == "interrupted"
        assert terminal["budget_stopped"] is True
    cause = [
        json.loads(line)["event_id"]
        for path in (harness / ".graphtraj/state/worldline").glob("*.jsonl")
        for line in path.read_text(encoding="utf-8").splitlines()
    ][-1]
    blocked = run_process(
        runner_operation(
            installed_commands,
            "send",
            reviewer_mappings[0]["alias"],
            "--instruction",
            "Start another Review.",
            "--caused-by-event-id",
            cause,
        ),
        cwd=harness,
        env=run_environment,
    )
    assert blocked.returncode == 1
    assert yaml.safe_load(blocked.stdout)["error"]["code"] == "authority-denied"


def test_installed_runner_stops_final_leader_before_acceptance(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    harness, _, integration, environment = configure_harness(
        installed_commands, temporary_git_repository, fake_codex, tmp_path
    )
    _register_ready_task(
        installed_commands, harness, body=_budget_body(total=1)
    )
    clock = tmp_path / "final-leader-clock"
    clock.write_text(str(time.time()), encoding="utf-8")
    controls = tmp_path / "final-leader-controls"
    controls.mkdir()
    (controls / "sitecustomize.py").write_text(
        "import os\n"
        "from pathlib import Path\n"
        "try:\n"
        "    import graphtraj.execution.execution_budget as budget\n"
        "except ModuleNotFoundError:\n"
        "    pass\n"
        "else:\n"
        "    budget.time.time = lambda: float(Path(os.environ['BUDGET_CLOCK']).read_text())\n"
        "    budget.random.uniform = lambda lower, upper: lower\n"
        "    budget.random.random = lambda: 0.99\n",
        encoding="utf-8",
    )
    batch = harness / "final-leader-stop-batch.yml"
    batch.write_text(
        "tasks:\n"
        "  - task_id: \"76\"\n"
        "    task_name: session-alias-control\n"
        "    role: coding-team.team-leader\n",
        encoding="utf-8",
    )
    run_environment = {
        **environment,
        "BUDGET_CLOCK": str(clock),
        "FAKE_CODEX_APPEND_LOG": "1",
        "FAKE_CODEX_CAPTURE_STDIN": "1",
        "FAKE_CODEX_CAPTURE_ROLE": "1",
        "FAKE_CODEX_FINAL_LEADER_CLOCK": str(clock),
        "FAKE_CODEX_LIFECYCLE_ACTION": "complete-team-round",
        "GRAPHTRAJ_AGENT_RUNNER": str(installed_commands.product),
        "PYTHONPATH": str(controls),
    }
    result = run_process(
        [*installed_commands.delivery, "--swarm-input", str(batch)],
        cwd=harness,
        env=run_environment,
        timeout=30,
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert yaml.safe_load(result.stdout)["tasks"][0]["launch_status"] == "stopped"
    task_directory = harness / ".graphtraj/state/tasks/76-session-alias-control"
    state = yaml.safe_load((task_directory / "task.yml").read_text(encoding="utf-8"))
    assert state["status"] == "implementing"
    assert state["current_candidate"] is None
    usage = yaml.safe_load((task_directory / "execution-budget.yml").read_text())
    assert usage["stopped"] is True
    assert all(notice.get("channel_written", False) for notice in usage["parent_notices"])
    leader_inputs = [
        json.loads(line)["stdin"]
        for line in fake_codex.log_file.read_text(encoding="utf-8").splitlines()
        if json.loads(line).get("role") == "team-leader"
        and "stdin" in json.loads(line)
    ]
    leader_mappings = [
        yaml.safe_load(path.read_text(encoding="utf-8"))
        for path in (harness / ".graphtraj/runner/sessions").glob("*/mapping.yml")
        if yaml.safe_load(path.read_text(encoding="utf-8"))["role"] == "team-leader"
    ]
    assert len(leader_mappings) == 1
    candidate = next(json.loads(line)['candidate']
                     for shard in (harness / '.graphtraj/state/worldline').glob('*.jsonl')
                     for line in shard.read_text().splitlines()
                     if json.loads(line)['event'] == 'result-submitted')
    round_directory = task_directory / "teams/1/rounds/1"
    preserved_reports = {
        name: (round_directory / name).read_bytes()
        for name in ("engineer.md", "validation.md", "standards.md", "spec.md")
    }
    usage_before = yaml.safe_load((task_directory / "execution-budget.yml").read_text())
    stop_event = [
        json.loads(line)["event_id"]
        for path in (harness / ".graphtraj/state/worldline").glob("*.jsonl")
        for line in path.read_text(encoding="utf-8").splitlines()
    ][-1]
    diagnosis = harness / "stopped-team-diagnosis.md"
    diagnosis.write_text("Main diagnosed the sampled stop and chose continuation.\n")
    decision_file = harness / "continuation-decision.yml"
    decision_file.write_text(
        yaml.safe_dump(
            {
                "event": "task-continuation-decided",
                "caused_by_event_ids": [stop_event],
                "evidence_refs": ["stopped-team-diagnosis.md"],
                "decision": "continue",
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    decision = run_process(
        [
            str(installed_commands.product),
            "worldline",
            "append",
            "--event-file",
            str(decision_file),
        ],
        cwd=harness,
    )
    assert decision.returncode == 0, decision.stderr
    decision_id = yaml.safe_load(decision.stdout)["event_id"]
    revision_file = harness / "continuation-budget-revision.yml"
    revision_file.write_text(
        yaml.safe_dump(
            {
                "product_preserving": True,
                "caused_by_event_ids": [decision_id],
                "evidence_refs": ["stopped-team-diagnosis.md"],
                "tasks": [
                    {
                        "task_id": "76",
                        "task_name": "session-alias-control",
                        "source": "https://github.com/example/project/issues/76",
                        "title": "Session Alias Control",
                        "body": _budget_body(
                            total=10,
                            revision_reason="Main accepted the retained stop diagnosis.",
                        ),
                        "dependencies": [],
                        "dependency_artifacts": {},
                        "schema_version": 2,
                        "parent_id": None,
                        "disposition": "active",
                        "replaced_by": [],
                        "retirement_reason": None,
                        "current_definition": current_definition(harness / ".graphtraj/state", "76"),
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    revised = run_process(
        [
            str(installed_commands.product),
            "task",
            "revise",
            "--revision-file",
            str(revision_file),
        ],
        cwd=harness,
    )
    assert revised.returncode == 0, revised.stderr
    ordinary_dispatch = run_process(
        [*installed_commands.delivery, "--swarm-input", str(batch)],
        cwd=harness,
        env=run_environment,
        timeout=30,
    )
    assert ordinary_dispatch.returncode == 1, ordinary_dispatch.stderr
    assert yaml.safe_load(ordinary_dispatch.stdout)["tasks"][0]["launch_status"] == "stopped"
    (integration / "other-task-in-progress.txt").write_text(
        "temporary work from another Task\n", encoding="utf-8"
    )

    continued = run_process(
        [
            *installed_commands.delivery,
            "continue",
            "--task-id",
            "76",
            "--caused-by-event-id",
            decision_id,
        ],
        cwd=harness,
        env=run_environment,
        timeout=30,
    )

    assert continued.returncode == 0, continued.stdout + continued.stderr
    continuation = yaml.safe_load(continued.stdout)
    assert continuation["tasks"]
    assert all(task["send_status"] == "sent" for task in continuation["tasks"])
    from runner_fixtures import wait_for_task_status
    wait_for_task_status(installed_commands, harness, "76", "awaiting-integration")
    state = yaml.safe_load((task_directory / "task.yml").read_text(encoding="utf-8"))
    assert state["status"] == "awaiting-integration"
    assert state["active_team_ordinal"] == 1
    assert state["current_candidate"] == candidate
    assert {
        name: (round_directory / name).read_bytes()
        for name in preserved_reports
    } == preserved_reports
    usage = yaml.safe_load((task_directory / "execution-budget.yml").read_text())
    assert usage["stopped"] is False
    for field in (
        "started_at",
        "sessions",
        "corrections",
        "allowance_minutes",
        "stopping_checks",
        "notifications",
        "parent_notices",
    ):
        assert usage[field] == usage_before[field]
    assert usage["budget"]["execution_budget"]["estimated_minutes"]["total"] == 10
    events = [
        json.loads(line)
        for path in (harness / ".graphtraj/state/worldline").glob("*.jsonl")
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    continued_event = next(
        event for event in events if event["event_id"] == continuation["continuation_event_id"]
    )
    assert continued_event["caused_by_event_ids"] == [decision_id]


def test_installed_runner_delivers_elapsed_notices_to_final_leader(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    harness, _, _, environment = configure_harness(
        installed_commands, temporary_git_repository, fake_codex, tmp_path
    )
    _register_ready_task(
        installed_commands, harness, body=_budget_body(total=2.5)
    )
    clock = tmp_path / "final-leader-notice-clock"
    clock.write_text(str(time.time()), encoding="utf-8")
    controls = tmp_path / "final-leader-notice-controls"
    controls.mkdir()
    (controls / "sitecustomize.py").write_text(
        "import os\n"
        "from pathlib import Path\n"
        "try:\n"
        "    import graphtraj.execution.execution_budget as budget\n"
        "except ModuleNotFoundError:\n"
        "    pass\n"
        "else:\n"
        "    budget.time.time = lambda: float(Path(os.environ['BUDGET_CLOCK']).read_text())\n"
        "    budget.random.uniform = lambda lower, upper: lower\n"
        "    budget.random.random = lambda: 0.99\n",
        encoding="utf-8",
    )
    batch = harness / "final-leader-notice-batch.yml"
    batch.write_text(
        "tasks:\n"
        "  - task_id: \"76\"\n"
        "    task_name: session-alias-control\n"
        "    role: coding-team.team-leader\n",
        encoding="utf-8",
    )
    result = run_process(
        [*installed_commands.delivery, "--swarm-input", str(batch)],
        cwd=harness,
        env={
            **environment,
            "BUDGET_CLOCK": str(clock),
            "FAKE_CODEX_APPEND_LOG": "1",
            "FAKE_CODEX_CAPTURE_STDIN": "1",
            "FAKE_CODEX_CAPTURE_ROLE": "1",
            "FAKE_CODEX_FINAL_LEADER_CLOCK": str(clock),
            "FAKE_CODEX_LIFECYCLE_ACTION": "complete-team-round",
            "GRAPHTRAJ_AGENT_RUNNER": str(installed_commands.product),
            "PYTHONPATH": str(controls),
        },
        timeout=30,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert yaml.safe_load(result.stdout)["tasks"][0]["launch_status"] == "launched"
    task = harness / ".graphtraj/state/tasks/76-session-alias-control"
    state = yaml.safe_load((task / "task.yml").read_text(encoding="utf-8"))
    assert state["status"] == "awaiting-integration"
    usage = yaml.safe_load((task / "execution-budget.yml").read_text())
    assert usage["stopped"] is False
    assert len(usage["parent_notices"]) == 2
    assert all(notice.get("channel_written", False) for notice in usage["parent_notices"])
    notices = _stderr_notices(result.stderr)
    assert [notice["threshold"]["kind"] for notice in notices] == [
        "elapsed_minutes", "additional_allowance",
    ]
    assert all(not notice["delivered"] for notice in usage["parent_notices"])


def test_installed_runner_uses_a_revised_budget_while_its_worker_is_running(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    harness, _, _, environment = configure_harness(
        installed_commands, temporary_git_repository, fake_codex, tmp_path
    )
    release = tmp_path / "release-revised-engineer"
    environment = {**environment, "FAKE_CODEX_RELEASE_FILE": str(release)}
    revised = _budget_body(
        total=0.01,
        revision_reason="Caller approved the observed Runtime wait before dispatch continued",
    )

    with engineer_probe(
        installed_commands,
        harness,
        fake_codex,
        environment,
        body=_budget_body(total=5),
    ) as (engineer, _, _):
        evidence = harness / "budget-revision.md"
        evidence.write_text("Caller approved the revised elapsed budget.\n", encoding="utf-8")
        revision = harness / "budget-revision.yml"
        revision_document = {
            "product_preserving": True,
            "caused_by_event_ids": [],
            "evidence_refs": ["budget-revision.md"],
            "tasks": [
                {
                    "task_id": "82",
                    "task_name": "adapter-probe",
                    "source": "https://github.com/example/project/issues/82",
                    "title": "Adapter Probe",
                    "body": _budget_body(total=0.01),
                    "dependencies": [],
                    "dependency_artifacts": {},
                    "schema_version": 2,
                    "parent_id": None,
                    "disposition": "active",
                    "replaced_by": [],
                    "retirement_reason": None,
                    "current_definition": current_definition(harness / ".graphtraj/state", "82"),
                }
            ],
        }
        revision.write_text(
            yaml.safe_dump(revision_document, sort_keys=False),
            encoding="utf-8",
        )
        unapproved = run_process(
            [
                str(installed_commands.product),
                "task",
                "revise",
                "--revision-file",
                str(revision),
            ],
            cwd=harness,
        )
        assert unapproved.returncode == 1
        assert "requires its reason" in unapproved.stderr
        revision_document["tasks"][0]["body"] = revised
        revision.write_text(
            yaml.safe_dump(revision_document, sort_keys=False),
            encoding="utf-8",
        )
        revised_result = run_process(
            [
                str(installed_commands.product),
                "task",
                "revise",
                "--revision-file",
                str(revision),
            ],
            cwd=harness,
        )
        assert revised_result.returncode == 0, revised_result.stderr

        # The running Engineer observed the revised threshold and delivered
        # it to its direct parent, the Team Leader (3a6f351).
        [notice] = _parent_received_notices(
            harness, "82-adapter-probe", engineer, ["elapsed_minutes:0.01"],
        )
        assert notice["threshold"] == {"kind": "elapsed_minutes", "limit": 0.01}
        assert _notices(harness / "probe-output.log") == []
        task = harness / ".graphtraj/state/tasks/82-adapter-probe"
        state = yaml.safe_load((task / "task.yml").read_text(encoding="utf-8"))
        assert state["current_definition"].startswith("definitions/")
        # Each definition keeps the native task envelope before the authored
        # body (b069acf); the authored body keeps its budget front matter.
        assert initial_definition(task).read_text(encoding="utf-8").split("---\n", 2)[2].startswith(
            _budget_body(total=5).split("\n\n", 1)[0]
        )
        current = task / state["current_definition"]
        assert current.read_text(encoding="utf-8").split("---\n", 2)[2].startswith(
            revised.split("\n\n", 1)[0]
        )
        usage = yaml.safe_load((task / "execution-budget.yml").read_text(encoding="utf-8"))
        assert usage["budget"]["execution_budget"]["revision_reason"] == (
            "Caller approved the observed Runtime wait before dispatch continued"
        )
        release.touch()






def test_installed_send_notifies_its_caller_while_a_budgeted_resume_runs(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    harness, _, _, environment = configure_harness(
        installed_commands, temporary_git_repository, fake_codex, tmp_path
    )
    _register_ready_task(
        installed_commands,
        harness,
        body=_budget_body(total=60),
    )
    batch = harness / "budget-send-batch.yml"
    batch.write_text(
        "tasks:\n"
        "  - task_id: \"76\"\n"
        "    task_name: session-alias-control\n"
        "    role: coding-team.team-leader\n",
        encoding="utf-8",
    )
    launched = run_process(
        [*installed_commands.delivery, "--swarm-input", str(batch)],
        cwd=harness,
        env={
            **environment,
            "FAKE_CODEX_LIFECYCLE_ACTION": "complete-team-round",
            "GRAPHTRAJ_AGENT_RUNNER": str(installed_commands.product),
        },
        timeout=30,
    )
    assert launched.returncode == 0, launched.stdout + launched.stderr
    task = harness / ".graphtraj/state/tasks/76-session-alias-control"
    team_file = task / "teams/1/team.yml"
    team = yaml.safe_load(team_file.read_text(encoding="utf-8"))
    team["current_round"] = 2
    team_file.write_text(yaml.safe_dump(team), encoding="utf-8")
    mapping_file = next(
        path
        for path in (harness / ".graphtraj/runner/sessions").glob("*/mapping.yml")
        if yaml.safe_load(path.read_text(encoding="utf-8"))["role"] == "team-leader"
    )
    mapping = yaml.safe_load(mapping_file.read_text(encoding="utf-8"))
    cause = [
        json.loads(line)["event_id"]
        for path in (harness / ".graphtraj/state/worldline").glob("*.jsonl")
        for line in path.read_text(encoding="utf-8").splitlines()
    ][-1]
    evidence = harness / "send-budget-revision.md"
    evidence.write_text("Caller approved the resumed elapsed budget.\n", encoding="utf-8")
    revision = harness / "send-budget-revision.yml"
    revised = _budget_body(
        total=0.01,
        revision_reason="Caller approved the retained Session retry budget",
    )
    revision.write_text(
        yaml.safe_dump(
            {
                "product_preserving": True,
                "caused_by_event_ids": [],
                "evidence_refs": ["send-budget-revision.md"],
                "tasks": [
                    {
                        "task_id": "76",
                        "task_name": "session-alias-control",
                        "source": "https://github.com/example/project/issues/76",
                        "title": "Session Alias Control",
                        "body": revised,
                        "dependencies": [],
                        "dependency_artifacts": {},
                        "schema_version": 2,
                        "parent_id": None,
                        "disposition": "active",
                        "replaced_by": [],
                        "retirement_reason": None,
                        "current_definition": current_definition(harness / ".graphtraj/state", "76"),
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    revised_result = run_process(
        [
            str(installed_commands.product),
            "task",
            "revise",
            "--revision-file",
            str(revision),
        ],
        cwd=harness,
    )
    assert revised_result.returncode == 0, revised_result.stderr

    release = tmp_path / "release-sent-leader"
    stdout = tmp_path / "send.stdout"
    stderr = tmp_path / "send.stderr"
    send_environment = {
        **environment,
        "FAKE_CODEX_EVENTS": json.dumps(
            [
                {"type": "thread.started", "thread_id": mapping["session"]},
                {"type": "turn.started"},
            ]
        ),
        "FAKE_CODEX_APPEND_LOG": "1",
        "FAKE_CODEX_CAPTURE_STDIN": "1",
        "FAKE_CODEX_CAPTURE_ROLE": "1",
        "FAKE_CODEX_RELEASE_FILE": str(release),
        "GRAPHTRAJ_AGENT_RUNNER": str(installed_commands.product),
    }
    with stdout.open("w+", encoding="utf-8") as out, stderr.open(
        "w+", encoding="utf-8"
    ) as err:
        sent = subprocess.Popen(
            runner_operation(
                installed_commands,
                "send",
                mapping["alias"],
                "--instruction",
                "Retry the retained Team Leader Session.",
                "--caused-by-event-id",
                cause,
            ),
            cwd=harness,
            env=send_environment,
            text=True,
            stdout=out,
            stderr=err,
        )
        try:
            assert sent.wait(timeout=10) == 0
            sent_document = yaml.safe_load(stdout.read_text(encoding="utf-8"))
            resumed_mapping = yaml.safe_load(
                (harness / ".graphtraj" / "runner" / "sessions" / mapping["alias"]
                 / "mapping.yml").read_text(encoding="utf-8")
            )
            # The continuation resumes the recorded Session as a new execution
            # and reports exactly that execution.
            assert sent_document == {
                "alias": mapping["alias"],
                "session": mapping["session"],
                "execution_id": resumed_mapping["execution_id"],
                "send_status": "sent",
            }
            # The resumed root Leader observes the revised threshold while it
            # runs; with no recorded parent it retains the notice (5066353).
            [notice] = _retained_root_notices(
                harness, "76-session-alias-control", mapping["alias"], ["elapsed_minutes:0.01"],
            )
            assert notice["threshold"] == {
                "kind": "elapsed_minutes",
                "limit": 0.01,
            }
            assert _notices(stderr) == [] and _notices(stdout) == []
            deadline = time.monotonic() + 5
            while True:
                running = run_process(
                    runner_operation(installed_commands, "status", mapping["alias"]),
                    cwd=harness,
                    env=environment,
                )
                if (
                    yaml.safe_load(running.stdout)["aliases"][0]["activity"]
                    == "running"
                    or time.monotonic() >= deadline
                ):
                    break
                time.sleep(0.02)
            assert yaml.safe_load(running.stdout)["aliases"][0]["activity"] == "running"
            assert yaml.safe_load(mapping_file.read_text(encoding="utf-8"))["session"] == mapping["session"]
            assert (mapping_file.parent / "resume.yml").is_file()
        finally:
            release.touch()
    wait_for_file(mapping_file.parent / "execution.yml")
    # The Runner records the follow-up cause in the Session's own records,
    # while the Trace entry reads the Runtime-owned Session file.
    assert cause in (mapping_file.parent / "events.jsonl").read_text(encoding="utf-8")
    assert (mapping_file.parent / "worker-stderr.log").is_file()

    usage_file = task / "execution-budget.yml"
    usage = yaml.safe_load(usage_file.read_text(encoding="utf-8"))
    clock = tmp_path / "send-stop-clock"
    clock.write_text(
        str(
            usage["started_at"]
            + (0.01 + usage["allowance_minutes"] + 2.1) * 60
        ),
        encoding="utf-8",
    )
    controls = tmp_path / "send-stop-controls"
    controls.mkdir()
    (controls / "sitecustomize.py").write_text(
        "import os\n"
        "from pathlib import Path\n"
        "try:\n"
        "    import graphtraj.execution.execution_budget as budget\n"
        "except ModuleNotFoundError:\n"
        "    pass\n"
        "else:\n"
        "    budget.time.time = lambda: float(Path(os.environ['BUDGET_CLOCK']).read_text())\n"
        "    budget.random.random = lambda: 0.99\n",
        encoding="utf-8",
    )
    stopped_environment = {
        **environment,
        "BUDGET_CLOCK": str(clock),
        "FAKE_CODEX_APPEND_LOG": "1",
        "FAKE_CODEX_CAPTURE_STDIN": "1",
        "FAKE_CODEX_CAPTURE_ROLE": "1",
        "FAKE_CODEX_LIFECYCLE_ACTION": "complete-team-round",
        "GRAPHTRAJ_AGENT_RUNNER": str(installed_commands.product),
        "PYTHONPATH": str(controls),
    }
    stopped_send = run_process(
        runner_operation(
            installed_commands,
            "send",
            mapping["alias"],
            "--instruction",
            "Continue the retained Leader work.",
            "--caused-by-event-id",
            cause,
        ),
        cwd=harness,
        env=stopped_environment,
    )
    assert stopped_send.returncode == 1, stopped_send.stderr
    assert yaml.safe_load(stopped_send.stdout)["error"]["code"] == "EXECUTION_BUDGET_STOPPED"
    # Only an explicit parent request collects the stopped Session's report.
    collected = run_process(
        runner_operation(
            installed_commands,
            "send",
            mapping["alias"],
            "--reports-only",
            "--instruction",
            "Report the retained result.",
            "--caused-by-event-id",
            cause,
        ),
        cwd=harness, env=stopped_environment,
    )
    assert collected.returncode == 0, collected.stdout + collected.stderr
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        usage = yaml.safe_load(usage_file.read_text(encoding="utf-8"))
        execution_file = mapping_file.parent / "execution.yml"
        if (
            usage["stopped"]
            and execution_file.is_file()
            and yaml.safe_load(execution_file.read_text(encoding="utf-8"))[
                "outcome"
            ]
            == "completed"
        ):
            break
        time.sleep(0.02)
    assert yaml.safe_load(execution_file.read_text(encoding="utf-8"))[
        "outcome"
    ] == "completed"
    leader_inputs = [
        json.loads(line)["stdin"]
        for line in fake_codex.log_file.read_text(encoding="utf-8").splitlines()
        if json.loads(line).get("role") == "team-leader"
        and "stdin" in json.loads(line)
    ]
    assert "Execution was stopped by Runner" in leader_inputs[-1]
    usage = yaml.safe_load(usage_file.read_text(encoding="utf-8"))
    assert usage["stopped"] is True
    # No caller channel outlives a send, and the root has no parent: every
    # notice, the stop included, stays retained rather than claimed delivered.
    assert usage["parent_notices"] and not any(
        notice["delivered"] or notice.get("channel_written", False) for notice in usage["parent_notices"]
    )
    assert (task / "teams/1/rounds/2/leader.md").is_file()


def test_installed_send_delivers_elapsed_notices_to_the_resumed_leader(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    harness, _, _, environment = configure_harness(
        installed_commands, temporary_git_repository, fake_codex, tmp_path
    )
    _register_ready_task(
        installed_commands, harness, body=_budget_body(total=1)
    )
    clock = tmp_path / "detached-leader-clock"
    clock.write_text(str(time.time()), encoding="utf-8")
    started = float(clock.read_text(encoding="utf-8"))
    controls = tmp_path / "detached-leader-controls"
    controls.mkdir()
    (controls / "sitecustomize.py").write_text(
        "import os\n"
        "from pathlib import Path\n"
        "try:\n"
        "    import graphtraj.execution.execution_budget as budget\n"
        "except ModuleNotFoundError:\n"
        "    pass\n"
        "else:\n"
        "    budget.time.time = lambda: float(Path(os.environ['BUDGET_CLOCK']).read_text())\n"
        "    budget.random.uniform = lambda lower, upper: lower\n"
        "    budget.random.random = lambda: 0.99\n",
        encoding="utf-8",
    )
    batch = harness / "detached-leader-notices-batch.yml"
    batch.write_text(
        "tasks:\n"
        "  - task_id: \"76\"\n"
        "    task_name: session-alias-control\n"
        "    role: coding-team.team-leader\n",
        encoding="utf-8",
    )
    run_environment = {
        **environment,
        "BUDGET_CLOCK": str(clock),
        "FAKE_CODEX_APPEND_LOG": "1",
        "FAKE_CODEX_CAPTURE_STDIN": "1",
        "FAKE_CODEX_CAPTURE_ROLE": "1",
        "FAKE_CODEX_LIFECYCLE_ACTION": "complete-team-round",
        "GRAPHTRAJ_AGENT_RUNNER": str(installed_commands.product),
        "PYTHONPATH": str(controls),
    }
    completed = run_process(
        [*installed_commands.delivery, "--swarm-input", str(batch)],
        cwd=harness,
        env=run_environment,
        timeout=30,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    alias = yaml.safe_load(completed.stdout)["tasks"][0]["alias"]
    config_file = harness / ".graphtraj/config.yml"
    config = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    config["agent_runner"]["max_concurrency"] = 1
    config_file.write_text(yaml.safe_dump(config), encoding="utf-8")
    cause = [
        json.loads(line)["event_id"]
        for path in (harness / ".graphtraj/state/worldline").glob("*.jsonl")
        for line in path.read_text(encoding="utf-8").splitlines()
    ][-1]
    release = tmp_path / "release-detached-leader-notices"
    run_environment.pop("FAKE_CODEX_LIFECYCLE_ACTION")
    run_environment["FAKE_CODEX_RELEASE_FILE"] = str(release)
    usage_file = (
        harness
        / ".graphtraj/state/tasks/76-session-alias-control/execution-budget.yml"
    )
    stdout = tmp_path / "detached-leader-notices.stdout"
    stderr = tmp_path / "detached-leader-notices.stderr"
    with stdout.open("w", encoding="utf-8") as out, stderr.open(
        "w", encoding="utf-8"
    ) as err:
        sent = subprocess.Popen(
            runner_operation(
                installed_commands,
                "send",
                alias,
                "--instruction",
                "Inspect the retained result.",
                "--caused-by-event-id",
                cause,
            ),
            cwd=harness,
            env=run_environment,
            text=True,
            stdout=out,
            stderr=err,
        )
        assert sent.wait(timeout=10) == 0
    clock.write_text(str(started + 67), encoding="utf-8")
    try:
        # The resumed root Leader observes both thresholds while it still
        # runs and, with no recorded parent, retains them (5066353, 3a6f351).
        notices = _retained_root_notices(
            harness, "76-session-alias-control", alias,
            ["elapsed_minutes:1", "additional_allowance:0.1"],
        )
        assert not release.exists()
        assert [notice["threshold"]["kind"] for notice in notices] == [
            "elapsed_minutes", "additional_allowance",
        ]
        assert _notices(stderr) == [] and _notices(stdout) == []
    finally:
        release.touch()


def test_installed_send_collects_reports_without_sampling_the_stop(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    """A report collection returns existing evidence without a stopping sample."""

    harness, _, _, environment = configure_harness(
        installed_commands, temporary_git_repository, fake_codex, tmp_path
    )
    _register_ready_task(
        installed_commands, harness, body=_budget_body(total=1)
    )
    clock = tmp_path / "report-collection-clock"
    clock.write_text(str(time.time()), encoding="utf-8")
    started = float(clock.read_text(encoding="utf-8"))
    controls = tmp_path / "report-collection-controls"
    controls.mkdir()
    (controls / "sitecustomize.py").write_text(
        "import os\n"
        "from pathlib import Path\n"
        "try:\n"
        "    import graphtraj.execution.execution_budget as budget\n"
        "except ModuleNotFoundError:\n"
        "    pass\n"
        "else:\n"
        "    budget.time.time = lambda: float(Path(os.environ['BUDGET_CLOCK']).read_text())\n"
        "    budget.random.uniform = lambda lower, upper: lower\n"
        "    budget.random.random = lambda: 0.99\n",
        encoding="utf-8",
    )
    batch = harness / "report-collection-batch.yml"
    batch.write_text(
        "tasks:\n"
        "  - task_id: \"76\"\n"
        "    task_name: session-alias-control\n"
        "    role: coding-team.team-leader\n",
        encoding="utf-8",
    )
    run_environment = {
        **environment,
        "BUDGET_CLOCK": str(clock),
        "FAKE_CODEX_APPEND_LOG": "1",
        "FAKE_CODEX_CAPTURE_STDIN": "1",
        "FAKE_CODEX_CAPTURE_ROLE": "1",
        "FAKE_CODEX_LIFECYCLE_ACTION": "complete-team-round",
        "GRAPHTRAJ_AGENT_RUNNER": str(installed_commands.product),
        "PYTHONPATH": str(controls),
    }
    completed = run_process(
        [*installed_commands.delivery, "--swarm-input", str(batch)],
        cwd=harness,
        env=run_environment,
        timeout=30,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    alias = yaml.safe_load(completed.stdout)["tasks"][0]["alias"]
    cause = [
        json.loads(line)["event_id"]
        for path in (harness / ".graphtraj/state/worldline").glob("*.jsonl")
        for line in path.read_text(encoding="utf-8").splitlines()
    ][-1]
    usage_file = (
        harness
        / ".graphtraj/state/tasks/76-session-alias-control/execution-budget.yml"
    )
    retained = yaml.safe_load(usage_file.read_text(encoding="utf-8"))
    assert retained["stopping_checks"] == 0
    assert retained["stopped"] is False

    # The Task is already past its planned budget, its allowance and the
    # first stopping interval when Main collects the existing conclusion,
    # which is the reported failure.
    clock.write_text(str(started + 190), encoding="utf-8")
    release = tmp_path / "release-report-collection"
    instruction = "Return the acceptance conclusion from the retained evidence."
    send_environment = {
        **run_environment,
        "FAKE_CODEX_RELEASE_FILE": str(release),
    }
    send_environment.pop("FAKE_CODEX_LIFECYCLE_ACTION", None)
    try:
        sent = run_process(
            runner_operation(
                installed_commands,
                "send",
                alias,
                "--instruction",
                instruction,
                "--caused-by-event-id",
                cause,
                "--reports-only",
            ),
            cwd=harness,
            env=send_environment,
            timeout=30,
        )
        assert sent.returncode == 0, sent.stdout + sent.stderr
        time.sleep(1.0)
        usage = yaml.safe_load(usage_file.read_text(encoding="utf-8"))
        assert usage["stopping_checks"] == 0
        assert usage["stopped"] is False
        # Only the idle timer's elapsed notices (445) may appear; never a stop.
        assert all(key.startswith(("elapsed_minutes:", "additional_allowance:"))
                   for key in usage["notifications"])
        assert usage["sessions"]["team_leader"] == 1
        leader_inputs = [
            json.loads(line)["stdin"]
            for line in fake_codex.log_file.read_text(encoding="utf-8").splitlines()
            if json.loads(line).get("role") == "team-leader"
            and "stdin" in json.loads(line)
        ]
        assert leader_inputs and instruction in leader_inputs[-1]

        # The same Task still samples a stop for ordinary budget control.
        import graphtraj.execution.execution_budget as budget_module

        real_time = budget_module.time.time
        real_random = budget_module.random.random
        budget_module.time.time = lambda: float(clock.read_text(encoding="utf-8"))
        budget_module.random.random = lambda: 0.99
        try:
            monitor = execution_budget_monitor(
                usage_file.parent, "76", "session-alias-control"
            )
            assert monitor is not None
            assert monitor.check("team-leader", "team-lead") is True
        finally:
            budget_module.time.time = real_time
            budget_module.random.random = real_random
        sampled = yaml.safe_load(usage_file.read_text(encoding="utf-8"))
        assert sampled["stopping_checks"] == 1
        assert any(
            notice.startswith("stochastic_stop")
            for notice in sampled["notifications"]
        )
    finally:
        release.touch()


def _read_pipe_to_eof(descriptor: int, timeout: float) -> tuple[bytes, bool]:
    """Read one caller pipe until it closes, reporting whether it closed."""

    deadline = time.monotonic() + timeout
    data = b""
    while True:
        remaining = max(0.0, deadline - time.monotonic())
        ready, _, _ = select.select([descriptor], [], [], remaining)
        if not ready:
            return data, False
        chunk = os.read(descriptor, 8192)
        if not chunk:
            return data, True
        data += chunk


def test_installed_send_retains_a_late_stop_without_an_awaiting_call(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    """A stop after `send` returned has no in-band call to return through.

    The acknowledged caller is gone before the Worker samples the stop, so the
    delivery stays retained in the Task's budget state instead of being
    queued into Main's native input.
    """
    import pytest
    from graphtraj.runtimes.replacement import caller_runtime

    if caller_runtime() != 'codex':
        pytest.skip('a CODEX_THREAD_ID caller is verified by Codex process ancestry '
                    '(468b83f); this test process has no Codex ancestor')

    harness, _, _, environment = configure_harness(
        installed_commands, temporary_git_repository, fake_codex, tmp_path
    )
    _register_ready_task(installed_commands, harness, body=_budget_body(total=1))
    clock = tmp_path / "late-stop-clock"
    clock.write_text(str(time.time()), encoding="utf-8")
    started = float(clock.read_text(encoding="utf-8"))
    controls = tmp_path / "late-stop-controls"
    controls.mkdir()
    (controls / "sitecustomize.py").write_text(
        "import os\n"
        "from pathlib import Path\n"
        "try:\n"
        "    import graphtraj.execution.execution_budget as budget\n"
        "except ModuleNotFoundError:\n"
        "    pass\n"
        "else:\n"
        "    budget.time.time = lambda: float(Path(os.environ['BUDGET_CLOCK']).read_text())\n"
        "    budget.random.uniform = lambda lower, upper: lower\n"
        "    budget.random.random = lambda: 0.99\n",
        encoding="utf-8",
    )
    # The controlled `codex` on Main's PATH only records whether any native
    # client is started; the resumed Worker keeps its own Runtime executable.
    main_bin = tmp_path / "late-stop-main-bin"
    main_bin.mkdir()
    native_client = main_bin / "codex"
    native_client.write_text(
        "#!" + sys.executable + "\n"
        + Path(__file__).with_name("codex_stdio_peer.py").read_text()
    )
    native_client.chmod(0o755)
    protocol = tmp_path / "late-stop-main-protocol.jsonl"
    batch = harness / "late-stop-batch.yml"
    batch.write_text(
        "tasks:\n"
        "  - task_id: \"76\"\n"
        "    task_name: session-alias-control\n"
        "    role: coding-team.team-leader\n",
        encoding="utf-8",
    )
    run_environment = {
        **environment,
        "BUDGET_CLOCK": str(clock),
        "FAKE_CODEX_APPEND_LOG": "1",
        "FAKE_CODEX_CAPTURE_STDIN": "1",
        "FAKE_CODEX_CAPTURE_ROLE": "1",
        "FAKE_CODEX_LIFECYCLE_ACTION": "complete-team-round",
        "GRAPHTRAJ_AGENT_RUNNER": str(installed_commands.product),
        "PYTHONPATH": str(controls),
    }
    completed = run_process(
        [*installed_commands.delivery, "--swarm-input", str(batch)],
        cwd=harness,
        env=run_environment,
        timeout=30,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    alias = yaml.safe_load(completed.stdout)["tasks"][0]["alias"]
    cause = [
        json.loads(line)["event_id"]
        for path in (harness / ".graphtraj/state/worldline").glob("*.jsonl")
        for line in path.read_text(encoding="utf-8").splitlines()
    ][-1]
    release = tmp_path / "release-late-stop"
    send_environment = {
        **run_environment,
        "CODEX_THREAD_ID": "thread-main",
        "FAKE_CODEX_RELEASE_FILE": str(release),
        "PATH": str(main_bin) + os.pathsep + environment["PATH"],
        "PEER_PROTOCOL_LOG": str(protocol),
    }
    send_environment.pop("FAKE_CODEX_LIFECYCLE_ACTION", None)
    stderr = tmp_path / "late-stop.stderr"
    session_mapping_file = (
        harness / ".graphtraj" / "runner" / "sessions" / alias / "mapping.yml"
    )
    completed_mapping = yaml.safe_load(session_mapping_file.read_text(encoding="utf-8"))
    with stderr.open("w+", encoding="utf-8") as err:
        sent = subprocess.Popen(
            runner_operation(
                installed_commands,
                "send",
                alias,
                "--instruction",
                "Inspect the retained result.",
                "--caused-by-event-id",
                cause,
            ),
            cwd=harness,
            env=send_environment,
            text=True,
            stdout=subprocess.PIPE,
            stderr=err,
        )
        assert sent.wait(timeout=10) == 0
        assert sent.stdout is not None
        # The acknowledged caller neither waits for the Worker nor keeps its
        # own stdout, even though the continuation is alive with that Worker.
        document, closed = _read_pipe_to_eof(sent.stdout.fileno(), 5)
        assert closed, "the caller's stdout stayed open after send returned"
        resumed = yaml.safe_load(session_mapping_file.read_text(encoding="utf-8"))
        assert yaml.safe_load(document) == {
            "alias": alias,
            "session": completed_mapping["session"],
            "execution_id": resumed["execution_id"],
            "send_status": "sent",
        }
    usage_file = (
        harness
        / ".graphtraj/state/tasks/76-session-alias-control/execution-budget.yml"
    )
    clock.write_text(str(started + 260), encoding="utf-8")
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if yaml.safe_load(usage_file.read_text(encoding="utf-8"))["stopped"]:
                break
            time.sleep(0.02)
        assert yaml.safe_load(usage_file.read_text(encoding="utf-8"))["stopped"] is True
        # No native Main input is queued for this recovery; the awaiting call
        # already answered, so the stop is only retained in the budget state.
        assert not protocol.exists()

    finally:
        release.touch()




def test_retained_engineer_session_identity_keeps_its_planned_session(
    tmp_path: Path,
) -> None:
    """A retained Session counts under its actual stored Engineer identity."""
    task = tmp_path / "task"
    task.mkdir()
    (task / "task.yml").write_text(
        "current_definition: task.md\n", encoding="utf-8"
    )
    (task / "task.md").write_text(_budget_body(total=60), encoding="utf-8")
    monitor = execution_budget_monitor(task, "76", "session-alias-control")
    assert monitor is not None

    monitor.record_session("engineer", "engineer")

    usage = yaml.safe_load(
        (task / "execution-budget.yml").read_text(encoding="utf-8")
    )
    assert usage["sessions"]["engineer"] == 1
