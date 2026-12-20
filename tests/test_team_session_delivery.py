"""Coding Team delivery through the installed public Runner operations."""

from conftest import runner_operation
import json
import os
import shutil
import subprocess
import time
import tomllib
from pathlib import Path

import pytest
import yaml

from conftest import FakeCodex, InstalledCommands, run_process, wait_for_file
from runner_fixtures import configure_harness, wait_for_task_status
from test_managed_sessions import CALL
from test_task_graph import FIXTURE_BUDGET


def ready_team(root: Path, body: str, *, mark_ready: bool = True) -> Path:
    """Register an isolated Task using the public graph operations.

    ``mark_ready`` additionally records the retained manual ready status that
    earlier projects needed; readiness itself follows from the dependencies.
    """
    from graphtraj.graph.task_graph import register_task, update_task_state

    state = root / ".graphtraj/state"
    directory = register_task(state, root, {
        "task_id": "114", "task_name": "small-team",
        "source": "https://github.com/example/project/issues/114", "schema_version": 2, "parent_id": None, "disposition": "active", "replaced_by": [], "retirement_reason": None,
        "title": "Deliver a greeting", "dependencies": [], "dependency_artifacts": {},
        "body": body if body.startswith("---") else FIXTURE_BUDGET + body,
    })
    if mark_ready:
        (root / "readiness.md").write_text("This isolated Task is ready.\n")
        update_task_state(state, root, {
            "task_id": "114", "status": "ready", "active_team_ordinal": None,
            "worktree": None, "branch": None, "current_candidate": None,
            "caused_by_event_ids": [], "evidence_refs": ["readiness.md"],
        })
    return directory


def _launch_leader(installed_commands: InstalledCommands, root: Path, environment: dict) -> dict:
    """Dispatch the Task's Leader through the installed public launch entry."""
    environment.update(
        FAKE_CODEX_LIFECYCLE_ACTION="complete-team-round",
        GRAPHTRAJ_AGENT_RUNNER=str(installed_commands.product),
    )
    environment.pop("PYTHONPATH", None)
    result = run_process([
        str(installed_commands.product.with_name("python")), "-c", CALL, str(root),
        json.dumps(["launch", {"tasks": [{
            "task_id": "114", "task_name": "small-team", "role": "team-leader",
        }]}]),
    ], cwd=root, env=environment, timeout=30)
    return json.loads(result.stdout)["tasks"][0]


def test_retired_dispatch_depth_loads_and_the_role_tree_alone_bounds_depth(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    """An existing dispatch_depth no longer limits the Leader's direct children.

    The Task is never marked ready by hand: active with complete dependencies,
    it is dispatchable as registered.
    """
    root, _, _, environment = configure_harness(
        installed_commands, temporary_git_repository, fake_codex, tmp_path,
    )
    ready_team(root, "Deliver one complete Team Round.", mark_ready=False)
    configuration_file = root / ".graphtraj/config.yml"
    configuration = yaml.safe_load(configuration_file.read_text())
    configuration["agent_runner"]["dispatch_depth"] = 1
    configuration_file.write_text(yaml.safe_dump(configuration))
    graph = yaml.safe_load(run_process([str(installed_commands.product), "task", "graph"], cwd=root).stdout)
    assert [(task["status"], task["ready"]) for task in graph["tasks"]] == [("pending", True)]

    task = _launch_leader(installed_commands, root, environment)

    assert task["launch_status"] == "launched", task
    wait_for_task_status(installed_commands, root, "114", "awaiting-integration")
    mappings = [yaml.safe_load(path.read_text()) for path in
                (root / ".graphtraj/runner/sessions").glob("*/mapping.yml")]
    assert {mapping["role"] for mapping in mappings} >= {"team-leader", "engineer"}


def test_a_leader_dispatches_two_same_role_members_in_one_turn(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    """Two swarm calls in one turn start two engineers with their own identities.

    Repeating a registered dispatch and dispatching outside the role_tree stay refused.
    """
    root, worktrees, _, environment = configure_harness(
        installed_commands, temporary_git_repository, fake_codex, tmp_path,
    )
    directory = ready_team(root, "Deliver one complete Team Round.")
    environment["FAKE_CODEX_PARALLEL_ENGINEERS"] = "1"

    task = _launch_leader(installed_commands, root, environment)

    assert task["launch_status"] == "launched", task
    wait_for_task_status(installed_commands, root, "114", "awaiting-integration")
    scratch = worktrees / "114-small-team" / ".scratch"
    first, second, repeated = json.loads((scratch / "parallel-registrations.json").read_text())
    prefix = "114-small_team-handover0-engineer@"
    assert first["returncode"] == 0, first
    assert [child["alias"] for child in yaml.safe_load(first["stdout"])["tasks"]] == [prefix + "engineer"]
    assert second["returncode"] == 0, second
    assert [child["alias"] for child in yaml.safe_load(second["stdout"])["tasks"]] == [
        prefix + "engineer", prefix + "engineer_2",
    ]
    assert repeated["returncode"] != 0
    assert yaml.safe_load(repeated["stdout"])["error"] == {
        "code": "invalid-input",
        "message": "A Batch cannot repeat the same task entry; give each member its own instruction.",
    }

    engineers = [yaml.safe_load(path.read_text()) for path in
                 (root / ".graphtraj/runner/sessions").glob("*/mapping.yml")]
    engineers = [mapping for mapping in engineers if mapping["role"] == "engineer"]
    assert sorted(mapping["alias"] for mapping in engineers) == [prefix + "engineer", prefix + "engineer_2"]
    assert len({mapping["session"] for mapping in engineers}) == 2
    team = yaml.safe_load((directory / "teams/1/team.yml").read_text())
    assert {member["session_ref"] for member in team["members"].values()} >= {
        prefix + "engineer", prefix + "engineer_2",
    }
    for alias in (prefix + "engineer", prefix + "engineer_2"):
        reports = yaml.safe_load(run_process(
            [*installed_commands.delivery, "reports", alias], cwd=root, env=environment,
        ).stdout)
        assert len(reports["submissions"]) == 1, reports
    round_directory = directory / "teams/1/rounds/1"
    assert (round_directory / "engineer.md").is_file()
    assert (round_directory / "engineer-engineer_2.md").is_file()
    for name in ("nested.json", "nested-engineer_2.json"):
        nested = json.loads((scratch / name).read_text())
        assert nested["returncode"] != 0
        assert yaml.safe_load(nested["stdout"])["error"]["code"] == "authority-denied"


def test_a_ready_task_with_an_unmet_dependency_is_neither_shown_nor_dispatched_as_ready(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    """A stored ready status neither shows as dispatchable nor dispatches with an unmet dependency."""
    from graphtraj.graph.task_graph import register_task, update_task_state

    root, _, _, environment = configure_harness(
        installed_commands, temporary_git_repository, fake_codex, tmp_path,
    )
    state = root / ".graphtraj/state"
    register_task(state, root, {
        "task_id": "112", "task_name": "stage-summary",
        "source": "https://github.com/example/project/issues/112", "schema_version": 2, "parent_id": None, "disposition": "active", "replaced_by": [], "retirement_reason": None,
        "title": "Stage Summary", "body": "Group foundation and small team.", "dependencies": [], "dependency_artifacts": {},
    })
    register_task(state, root, {
        "task_id": "113", "task_name": "foundation",
        "source": "https://github.com/example/project/issues/113", "schema_version": 2, "parent_id": "112", "disposition": "active", "replaced_by": [], "retirement_reason": None,
        "title": "Foundation", "body": FIXTURE_BUDGET + "Deliver the foundation.", "dependencies": [], "dependency_artifacts": {},
    })
    register_task(state, root, {
        "task_id": "114", "task_name": "small-team",
        "source": "https://github.com/example/project/issues/114", "schema_version": 2, "parent_id": "112", "disposition": "active", "replaced_by": [], "retirement_reason": None,
        "title": "Deliver a greeting", "body": FIXTURE_BUDGET + "Deliver one complete Team Round.", "dependencies": ["113"],
        "dependency_artifacts": {"113": "foundation module and its tests"},
    })
    (root / "readiness.md").write_text("Marked ready by hand before this change.\n")
    update_task_state(state, root, {
        "task_id": "114", "status": "ready", "active_team_ordinal": None,
        "worktree": None, "branch": None, "current_candidate": None,
        "caused_by_event_ids": [], "evidence_refs": ["readiness.md"],
    })

    graph = yaml.safe_load(run_process([str(installed_commands.product), "task", "graph"], cwd=root).stdout)
    shown = {task["task_id"]: (task["status"], task["ready"]) for task in graph["tasks"]}
    assert shown == {"112": ("pending", True), "113": ("pending", True), "114": ("ready", False)}
    task = _launch_leader(installed_commands, root, environment)
    assert task["launch_status"] == "failed", task
    assert task["error"] == {
        "code": "operation-failed",
        "message": "The Task needs active disposition and completed dependencies.",
    }
    assert not list((root / ".graphtraj/runner/sessions").glob("*/mapping.yml"))


def test_a_projected_role_cannot_choose_the_launch_entry(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    """A carried role does not move a Batch dispatch off the caller's own route.

    A Session is identified by the process tree its command runs in, so the
    child-registration route a leaf must use is exercised where a real Session
    exists, and a Main caller stays on Main's route whatever it carries.
    """
    root, _, _, environment = configure_harness(
        installed_commands, temporary_git_repository, fake_codex, tmp_path,
    )
    ready_team(root, "Deliver one complete Team Round.")
    environment.update(
        GRAPHTRAJ_ROLE="engineer",
        GRAPHTRAJ_AGENT_RUNNER=str(installed_commands.product),
        FAKE_CODEX_LIFECYCLE_ACTION="complete-team-round",
    )
    environment.pop("PYTHONPATH", None)
    result = run_process([
        str(installed_commands.product.with_name("python")), "-c", CALL, str(root),
        json.dumps(["launch", {"tasks": [{
            "task_id": "114", "task_name": "small-team", "role": "team-leader",
        }]}]),
    ], cwd=root, env=environment, timeout=30)
    document = json.loads(result.stdout)
    assert "error" not in document, result.stdout
    assert document["tasks"][0]["launch_status"] == "launched", document
    wait_for_task_status(installed_commands, root, "114", "awaiting-integration")
    assert list((root / ".graphtraj/state/batches").glob("*.yml"))


@pytest.mark.parametrize("capacity", [2, 1])
def test_public_team_phases_and_parent_capacity_transfer(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
    capacity: int,
) -> None:
    """Observe implementation, fixed Review and acceptance while roles use shared capacity."""
    from graphtraj.execution.runner_status import read_alias_mapping
    from graphtraj.graph.delivery_worldline import read_worldline
    from graphtraj.graph.task_graph import read_graph
    from test_project_concurrency import observe_runtime, starts

    root, worktrees, _, environment = configure_harness(
        installed_commands, temporary_git_repository, fake_codex, tmp_path,
    )
    task = ready_team(root, "Deliver one complete Team Round.")
    state = root / ".graphtraj/state"
    assert read_graph(state)["tasks"][0]["status"] == "ready"
    configuration_file = root / ".graphtraj/config.yml"
    configuration = yaml.safe_load(configuration_file.read_text())
    configuration["agent_runner"]["max_concurrency"] = capacity
    configuration_file.write_text(yaml.safe_dump(configuration))
    engineer_release = root / "engineer-release"
    review_release = root / "review-release"
    environment.update(
        GRAPHTRAJ_AGENT_RUNNER=str(installed_commands.product),
        FAKE_CODEX_ENGINEER_RELEASE_FILE=str(engineer_release),
        FAKE_CODEX_REVIEW_RELEASE_FILE=str(review_release),
    )
    if capacity == 1:
        environment["FAKE_CODEX_SERIAL_TEAM"] = "1"
    environment.pop("PYTHONPATH", None)
    observe_runtime(fake_codex, root, environment)
    (root / "release").touch()
    process = subprocess.Popen([
        str(installed_commands.product.with_name("python")), "-c", CALL, str(root),
        json.dumps(["launch", {"tasks": [{
            "task_id": "114", "task_name": "small-team", "role": "team-leader",
        }]}]),
    ], cwd=root, env=environment, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    runner = root / ".graphtraj/runner"
    leader = "114-small_team-handover0-team_leader@team_leader"

    def statuses(aliases: list[str]) -> list[dict]:
        """Query through the installed Runner with this test's Runtime environment."""
        result = run_process(runner_operation(installed_commands, 'status', *aliases),
                             cwd=root, env=environment)
        assert result.returncode == 0, result.stdout + result.stderr
        return yaml.safe_load(result.stdout)['aliases']

    def running_child(alias: str) -> dict:
        """Read a child's public identity and status while its model work is held."""
        wait_for_file(runner / "sessions" / alias / "mapping.yml", timeout=20)
        mapping, _ = read_alias_mapping(runner, alias)
        assert mapping["parent"] == leader
        assert mapping["worktree_path"] == str(worktrees / "114-small-team")
        assert mapping["task_id"] == "114" and mapping["team_generation"] == 1
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            child, parent = statuses([alias, leader])
            if child['activity'] == 'running':
                break
            time.sleep(.05)
        assert child["activity"] == "running"
        assert child["alias"] == mapping["alias"]
        assert "session" not in child and "execution_id" not in child
        assert parent["activity"] == "idle" and parent["last_outcome"] == "completed"
        return mapping

    try:
        engineer = running_child("114-small_team-handover0-engineer@engineer")
        assert engineer["role"] == "engineer"
        assert read_graph(state)["tasks"][0]["status"] == "implementing"
        engineer_release.touch()
        assert running_child(
            "114-small_team-handover0-standards_reviewer@standards_reviewer"
        )["role"] == "standards-reviewer"
        if capacity == 2:
            assert running_child(
                "114-small_team-handover0-spec_reviewer@spec_reviewer"
            )["role"] == "spec-reviewer"
        reviewing = read_graph(state)["tasks"][0]
        assert reviewing["status"] == "implementing"
        candidate = next(event["candidate"] for event in read_worldline(state, root)
                         if event["event"] == "result-submitted")
        assert len(candidate) == 40
    finally:
        engineer_release.touch()
        review_release.touch()
        stdout, stderr = process.communicate(timeout=45)
    assert process.returncode == 0, stdout + stderr
    assert json.loads(stdout)["tasks"][0]["launch_status"] == "launched"
    wait_for_task_status(installed_commands, root, "114", "awaiting-integration")
    accepted = read_graph(state)["tasks"][0]
    assert accepted["status"] == "awaiting-integration"
    assert read_worldline(state, root)[-1]["candidate"] == candidate
    reports = task / "teams/1/rounds/1"
    assert {path.name for path in reports.iterdir()} == {
        "engineer.md", "validation.md", "standards.md", "spec.md", "leader.md",
    }
    assert all(candidate in path.read_text() for path in reports.iterdir())
    aliases = [path.parent.name for path in (runner / "sessions").glob("*/mapping.yml")]
    assert len(aliases) == 4
    assert all(item["activity"] == "idle" and item["last_outcome"] == "completed"
               for item in statuses(aliases))
    active = set()
    peak = 0
    for event in starts(root, 1):
        if event["kind"] == "start":
            active.add(event["pid"])
            peak = max(peak, len(active))
        else:
            active.remove(event["pid"])
        assert len(active) <= capacity
    assert not active and peak == capacity


@pytest.mark.skipif(
    os.environ.get("CODEX_TEAM_REAL") != "1",
    reason="explicit real Codex small-Team acceptance probe",
)
def test_real_small_team(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    fake_codex: FakeCodex,
    tmp_path: Path,
) -> None:
    """Require actual implementation, fixed-candidate reports and Leader acceptance."""
    root, worktrees, _, environment = configure_harness(
        installed_commands, temporary_git_repository, fake_codex, tmp_path,
    )
    real = shutil.which("codex")
    assert real
    fake_codex.executable.unlink()
    fake_codex.executable.symlink_to(real)
    native_home = root / "native-home"
    native_home.mkdir()
    operator = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    originals = {}
    for name in ("config.toml", "auth.json"):
        path = operator / name
        if path.is_file():
            originals[path] = path.read_bytes()
            shutil.copy2(path, native_home / name)
    config_file = native_home / "config.toml"
    config = tomllib.loads(config_file.read_text()) if config_file.exists() else {}
    model = os.environ.get("CODEX_TEAM_MODEL", config.get("model", "gpt-5.6"))
    roles_file = root / ".graphtraj/roles.yml"
    roles = yaml.safe_load(roles_file.read_text())
    for preset in [*roles["roles"]["coding_team"].values(), roles["roles"]["delivery_state"]]:
        preset.update(model=model, reasoning_effort="low")
    roles["roles"]["coding_team"]["team_leader"]["allow_runtime_swarm"] = False
    roles_file.write_text(yaml.safe_dump(roles))
    limits = root / ".graphtraj/config.yml"
    configuration = yaml.safe_load(limits.read_text())
    configuration["agent_runner"]["max_concurrency"] = int(os.environ.get("CODEX_TEAM_CAPACITY", "1"))
    limits.write_text(yaml.safe_dump(configuration))
    task_directory = ready_team(root, (
        "Implement greeting.py with greet(name: str) -> str returning 'Hello, ' + name + '!'. "
        "Add test_greeting.py with a standard-library unittest proving greet('Ada') == 'Hello, Ada!'. "
        "No dependencies. Commit the implementation and record actual validation and self-review. "
        "The Leader must run the normal Engineer, fixed candidate, Standards/Spec Review "
        "and final decision flow. This is an isolated validation Task."
    ))
    python = installed_commands.product.with_name("python")
    environment.update(CODEX_HOME=str(native_home))
    environment.pop("PYTHONPATH", None)
    environment["PATH"] = str(python.parent) + os.pathsep + environment["PATH"]
    instruction = (
        "For the team-leader only: select coding-team.engineer for this bounded probe. "
        "Use the installed public Python Runner operations for child registration: "
        f"{python} -c 'from pathlib import Path; from graphtraj.execution.runner_batch import parse_batch; "
        "from graphtraj.execution.runner_launch import launch_batch; "
        "print(launch_batch(parse_batch(...), Path.cwd()).document)'. "
        "Supply the actual task mapping in place of ...; then end this turn. "
        "At insufficient-capacity, register each Reviewer separately. "
        "Do not invoke native helpers."
    )
    document = {"tasks": [{
        "task_id": "114", "task_name": "small-team", "role": "team-leader",
        "instruction": instruction,
    }]}
    (root / "real-team-input.json").write_text(json.dumps(document, indent=2))
    control = {"root": str(root), "python": str(python), "runner": list(installed_commands.delivery)}
    (root / "real-team-control.json").write_text(json.dumps(control, indent=2))
    print("Real Team control: " + json.dumps(control), flush=True)

    def call(operation: str, arguments: list) -> dict:
        """Use #121's installed public controls and retain each actual response."""
        completed = run_process(
            [str(python), "-c", CALL, str(root), json.dumps([operation, arguments])],
            cwd=root, env=environment, timeout=12,
        )
        with (root / "real-team-operations.jsonl").open("a") as stream:
            stream.write(json.dumps({
                "operation": operation, "arguments": arguments,
                "returncode": completed.returncode,
                "stdout": completed.stdout, "stderr": completed.stderr,
            }) + "\n")
        assert completed.returncode == 0, completed.stdout + completed.stderr
        return json.loads(completed.stdout)

    observed_requests = set()

    def observe_requests() -> None:
        """Expose native requests for explicit operator replies; never choose a response."""
        for path in (root / ".graphtraj/runner/sessions").glob("*/mapping.yml"):
            pending = call("requests", [path.parent.name])
            for request in pending["requests"]:
                if request["request_token"] in observed_requests:
                    continue
                record = {"alias": pending["alias"], **request}
                with (root / "real-team-requests.jsonl").open("a") as stream:
                    stream.write(json.dumps(record) + "\n")
                observed_requests.add(request["request_token"])
                print("Inspect native request and reply through Runner: " + json.dumps(record), flush=True)

    timeout = float(os.environ.get("CODEX_TEAM_WAIT", "900"))
    process = None
    try:
        # File output lets the short-lived caller finish even while we inspect requests.
        with (
            (root / "real-team-stdout.log").open("w+") as stdout,
            (root / "real-team-stderr.log").open("w+") as stderr,
        ):
            process = subprocess.Popen(
                [str(python), "-c", CALL, str(root), json.dumps(["launch", document])],
                cwd=root, env=environment, text=True, stdout=stdout, stderr=stderr,
            )
            deadline = time.monotonic() + timeout
            while process.poll() is None:
                observe_requests()
                if time.monotonic() >= deadline:
                    raise subprocess.TimeoutExpired(process.args, timeout)
                try:
                    process.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    pass
            stdout.seek(0)
            stderr.seek(0)
            result = subprocess.CompletedProcess(
                process.args, process.returncode, stdout.read(), stderr.read(),
            )
        (root / "real-team-result.json").write_text(json.dumps({
            "returncode": result.returncode, "stdout": result.stdout, "stderr": result.stderr,
            "model": model, "max_concurrency": configuration["agent_runner"]["max_concurrency"],
        }, indent=2))
        assert result.returncode == 0, result.stdout + result.stderr
        task = json.loads(result.stdout)["tasks"][0]
        assert task["launch_status"] == "accepted", task
        worktree = worktrees / "114-small-team"
        verified = run_process([str(python), "-m", "unittest", "discover"], cwd=worktree)
        assert verified.returncode == 0, verified.stdout + verified.stderr
        checked = run_process([
            str(python), "-c", "from greeting import greet; assert greet('Ada') == 'Hello, Ada!'",
        ], cwd=worktree)
        assert checked.returncode == 0, checked.stdout + checked.stderr
        assert (worktree / "test_greeting.py").is_file()
        candidate = run_process(["git", "rev-parse", "HEAD"], cwd=worktree).stdout.strip()
        reports = task_directory / "teams/1/rounds/1"
        assert {path.name for path in reports.iterdir()} == {
            "engineer.md", "validation.md", "standards.md", "spec.md", "leader.md",
        }
        assert all(candidate in path.read_text() for path in reports.iterdir())
        assert "Decision: ACCEPT" in (reports / "leader.md").read_text()
        mappings = [yaml.safe_load(path.read_text()) for path in
                    (root / ".graphtraj/runner/sessions").glob("*/mapping.yml")]
        assert {mapping["role"] for mapping in mappings} == {
            "team-leader", "engineer", "standards-reviewer", "spec-reviewer", "delivery-state",
        }
        assert len({mapping["session"] for mapping in mappings}) == 5
        assert all(mapping["worktree_path"] == str(worktree) for mapping in mappings)
        assert all(mapping["parent"] == task["alias"] for mapping in mappings
                   if mapping["role"] != "team-leader")
    except subprocess.TimeoutExpired as error:
        (root / "real-team-result.json").write_text(json.dumps({
            "timeout": error.timeout, "model": model,
            "max_concurrency": configuration["agent_runner"]["max_concurrency"],
        }, indent=2))
        raise
    finally:
        cleanup = []
        try:
            observe_requests()  # Preserve outstanding native contents before interruption.
            for path in (root / ".graphtraj/runner/sessions").glob("*/mapping.yml"):
                alias = path.parent.name
                observed = call("status", [alias])["aliases"][0]
                cleanup.append(observed)
                if observed.get("activity") == "running":
                    cleanup.append(call("interrupt", [alias]))
            (root / "real-team-cleanup.json").write_text(json.dumps(cleanup, indent=2))
        finally:
            if process is not None and process.poll() is None:
                process.terminate()
                process.wait(timeout=15)
            assert all(path.read_bytes() == content for path, content in originals.items())
