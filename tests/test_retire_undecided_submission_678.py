"""Regression tests for #678: retired-member decision authority and retire undecided guard."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from graphtraj.execution.main_continuity import claim_main
from graphtraj.execution.runner_control import continue_member, owned_root_undecided_results
from graphtraj.execution.runner_models import RunnerError
from graphtraj.execution.runner_results import assign_session_reports
from graphtraj.execution.runner_retirement import (
    preview_retirement_proposal,
    retire_session,
    retire_stopped_session,
)
from graphtraj.execution.runner_status import NativeCaller, require_task_authority, runtime_caller
from graphtraj.graph.delivery_state import apply_delivery_state_request, read_team
from graphtraj.graph.delivery_worldline import read_worldline
from graphtraj.interfaces import tools
from graphtraj.runtimes.runtime_adapter import recovery_review
from graphtraj.teams.team_replacement import replace_session
from graphtraj.workspace.runner_project import discover_project
from test_result_submission import result_project


def _enable_project_roles(tmp_path: Path) -> Path:
    """Configure minimal roles.yml and git repository so discover_project and replace work."""
    for args in [
        ("init",),
        ("config", "user.email", "test@example.com"),
        ("config", "user.name", "Test"),
        ("commit", "--allow-empty", "-m", "Init"),
    ]:
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)
    from graphtraj.configuration.project_configuration import load_project_configuration

    dev_worktree = load_project_configuration(tmp_path).integration_worktree
    dev_worktree.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "worktree", "add", "-b", "dev", str(dev_worktree)],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )

    roles_file = tmp_path / ".graphtraj/roles.yml"
    roles_file.write_text(
        yaml.safe_dump({
            "roles": {
                "researcher": {"runtime": "codex", "model": "gpt-5.6-sol"},
                "analyst": {"runtime": "codex", "model": "gpt-5.6-sol"},
            },
            "role_tree": {
                "analyst": {"researcher": {}},
            },
        }),
        encoding="utf-8",
    )

    batch_file = tmp_path / ".graphtraj/runner/batches/batch.yml"
    batch_file.parent.mkdir(parents=True, exist_ok=True)
    batch_file.write_text(
        yaml.safe_dump({
            "tasks": [
                {
                    "task_id": "148",
                    "task_name": "research",
                    "role": "researcher",
                    "instruction": "Complete research task.",
                },
                {
                    "task_id": "148",
                    "task_name": "research",
                    "role": "analyst",
                    "instruction": "Lead research task.",
                },
            ],
        }),
        encoding="utf-8",
    )
    return batch_file


def _prepare_stopped_session(
    tmp_path: Path,
    runner: Path,
    team_file: Path,
    alias: str,
    *,
    parent: str | None = None,
    parent_connection: dict[str, Any] | None = None,
    batch_file: Path | None = None,
    role: str | None = None,
) -> dict[str, Any]:
    """Configure one idle Session with trace, session.yml, launch.yml, and execution.yml."""
    directory = runner / "sessions" / alias
    trace_file = team_file.parent / "traces" / alias / "events.jsonl"
    trace_file.parent.mkdir(parents=True, exist_ok=True)
    trace_file.write_text("", encoding="utf-8")

    mapping = yaml.safe_load((directory / "mapping.yml").read_text(encoding="utf-8"))
    mapping["parent"] = parent
    mapping["trace_file"] = str(trace_file)
    if role is not None:
        mapping["role"] = role
    if batch_file is not None:
        mapping["retained_batch_file"] = str(batch_file)
    if parent_connection is not None:
        mapping["parent_connection"] = dict(parent_connection)
    (directory / "mapping.yml").write_text(yaml.safe_dump(mapping), encoding="utf-8")
    (directory / "session.yml").write_text(
        yaml.safe_dump({"alias": alias, "session": mapping["session"]}),
        encoding="utf-8",
    )
    (directory / "launch.yml").write_text(
        yaml.safe_dump({"operation": "launch", "mapping": mapping}),
        encoding="utf-8",
    )
    (directory / "execution.yml").write_text(
        yaml.safe_dump({"outcome": "completed", "terminal_confirmed": True}),
        encoding="utf-8",
    )
    return mapping


def _simulate_preexisting_retired_member(
    tmp_path: Path,
    runner: Path,
    team_file: Path,
    alias: str,
    *,
    seat: str = "first",
    move_to_trace: bool = True,
    record_worldline_retirement: bool = True,
) -> tuple[dict[str, Any], Path]:
    """Simulate the #678 state where a member retired before its submission was decided."""
    state = tmp_path / "state"
    directory = runner / "sessions" / alias
    mapping = yaml.safe_load((directory / "mapping.yml").read_text(encoding="utf-8"))
    record = yaml.safe_load((directory / "session.yml").read_text(encoding="utf-8"))
    record["retirement"] = {"member": seat, "mapping": mapping}
    (directory / "session.yml").write_text(yaml.safe_dump(record), encoding="utf-8")
    (directory / "mapping.yml").unlink()

    if move_to_trace:
        retained = Path(mapping["trace_file"]).parent / "runner"
        directory.rename(retained)
        directory = retained

    if record_worldline_retirement:
        cause = next(
            event["event_id"]
            for event in reversed(read_worldline(state, tmp_path))
            if event.get("task_id") == mapping["task_id"]
        )
        request = {
            "phase": "retire-member",
            "task_id": mapping["task_id"],
            "member": seat,
            "session_ref": alias,
            "caused_by_event_ids": [cause],
            "evidence_refs": [(directory / "session.yml").relative_to(tmp_path).as_posix()],
        }
        apply_delivery_state_request(state, tmp_path, request, request)
    return mapping, directory


def _write_task_budget(tmp_path: Path, team_file: Path) -> Path:
    """Attach an execution_budget to Task 148's definition so rejection counts corrections."""
    task_dir = team_file.parent.parent.parent
    task_yml = yaml.safe_load((task_dir / "task.yml").read_text(encoding="utf-8"))
    definition_path = task_dir / task_yml["current_definition"]
    original = definition_path.read_text(encoding="utf-8")
    _, header, _ = original.split("---\n", 2)
    definition_path.chmod(0o644)
    definition_path.write_text(
        "---\n"
        + header
        + "---\n"
        "---\n"
        "difficulty: medium\n"
        "difficulty_reason: Regression test budget.\n"
        "execution_budget:\n"
        "  estimated_minutes:\n"
        "    total: 30\n"
        "  planned_sessions:\n"
        "    researcher: 1\n"
        "  correction_rounds: 2\n"
        "  estimation_note: Regression test.\n"
        "  on_exceed: Report progress.\n"
        "---\n"
        "Body.\n",
        encoding="utf-8",
    )
    definition_path.chmod(0o444)
    return task_dir


@pytest.mark.parametrize("move_to_trace", [True, False])
@pytest.mark.parametrize("decision", ["accepted", "rejected"])
def test_retired_root_member_main_decides_and_retains_evidence(
    tmp_path: Path,
    move_to_trace: bool,
    decision: str,
) -> None:
    """Direct Main recovers an already-retired root member's undecided submission."""
    runner, team_file, commit = result_project(tmp_path)
    task_dir = _write_task_budget(tmp_path, team_file)
    main_1 = {"runtime": "codex", "session": "main-session-1"}
    main_2 = {"runtime": "codex", "session": "main-session-2"}
    claim_main(runner, main_1, "codex:SessionStart:startup")
    _prepare_stopped_session(
        tmp_path, runner, team_file, "research@x1", parent=None, parent_connection=main_1,
    )

    with runtime_caller(runner, "research@x1"):
        submission = tools.submit_result(
            {
                "commit": commit,
                "result_refs": ["result.md"],
                "evidence_refs": ["result.md"],
                "completion": "Done before premature retire",
            },
            cwd=tmp_path,
        ).document

    _simulate_preexisting_retired_member(
        tmp_path, runner, team_file, "research@x1", move_to_trace=move_to_trace,
    )
    assert read_team(team_file)["members"]["first"]["session_ref"] is None

    # Continuing Main (M2) continues M1's root ownership via owns_main_root.
    claim_main(runner, main_2, "codex:SessionStart:resume")
    undecided_before = owned_root_undecided_results(tmp_path, main_2)
    assert len(undecided_before) == 1
    assert undecided_before[0][0]["alias"] == "research@x1"
    assert undecided_before[0][1]["event_id"] == submission["event_id"]

    # Untracked evidence retention works for the continuing Main owner.
    (tmp_path / "worktrees/research/extra.log").write_text("evidence log\n", encoding="utf-8")
    continuing_caller = NativeCaller(main_2["session"], main_2)
    with runtime_caller(runner, continuing_caller):
        retained = tools.retain_evidence(
            {"submission_id": submission["event_id"], "evidence_refs": ["extra.log"]},
            cwd=tmp_path,
        ).document
        decided = tools.decide_result(
            {
                "submission_id": submission["event_id"],
                "commit": commit,
                "decision": decision,
                "reason": "Checked after retirement.",
                "evidence_refs": retained["evidence_refs"],
            },
            cwd=tmp_path,
        ).document

    assert owned_root_undecided_results(tmp_path, main_2) == []
    graph_task = tools.read_current_graph({}, cwd=tmp_path).document["tasks"][0]
    if decision == "accepted":
        assert decided["event"] == "team-round-accepted"
        assert graph_task["status"] == "awaiting-integration"
    else:
        assert decided["event"] == "team-round-implementation-rejected"
        assert graph_task["status"] == "reworking"
        budget_state = yaml.safe_load((task_dir / "execution-budget.yml").read_text(encoding="utf-8"))
        assert budget_state["corrections"] == 1

        # Replacement member can occupy the vacant seat and submit Round 2.
        worktree = tmp_path / "worktrees/research"
        (worktree / "result.md").write_text("Corrected after retired rejection\n", encoding="utf-8")
        subprocess.run(["git", "commit", "-am", "Fix"], cwd=worktree, check=True, capture_output=True)
        corrected = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=worktree, text=True).strip()

        fresh = runner / "sessions/research@x4"
        fresh.mkdir()
        reports = assign_session_reports("researcher", "research@x4", 1, 1)
        (fresh / "mapping.yml").write_text(
            yaml.safe_dump({
                "alias": "research@x4",
                "runtime": "codex",
                "session": "native-research@x4",
                "task_id": "148",
                "team_generation": 1,
                "role": "researcher",
                "parent": None,
                "retained_batch_file": "batch.yml",
                "worktree_path": str(worktree),
                "trace_file": str(team_file.parent / "traces/research@x4/events.jsonl"),
                "worker_pid": 1,
                "runtime_pid": 1,
                "report_files": [str(path) for path in reports],
            }),
            encoding="utf-8",
        )
        replace_req = {
            "phase": "replace-member",
            "task_id": "148",
            "member": "first",
            "role": "researcher",
            "session_ref": "research@x4",
            "caused_by_event_ids": [decided["event_id"]],
            "evidence_refs": decided["evidence_refs"],
        }
        apply_delivery_state_request(tmp_path / "state", tmp_path, replace_req, replace_req)
        with runtime_caller(runner, "research@x4"):
            second = tools.submit_result(
                {
                    "commit": corrected,
                    "result_refs": ["result.md"],
                    "evidence_refs": ["result.md"],
                    "completion": "Corrected by replacement",
                },
                cwd=tmp_path,
            ).document
        assert second["round"] == 2
        assert read_team(team_file)["current_round"] == 2


@pytest.mark.parametrize("decision", ["accepted", "rejected"])
def test_retired_child_member_direct_parent_decides_and_non_parents_refused(
    tmp_path: Path,
    decision: str,
) -> None:
    """Direct parent Leader decides a retired child's submission; Main and siblings are refused."""
    runner, team_file, commit = result_project(tmp_path)
    _prepare_stopped_session(tmp_path, runner, team_file, "research@x3", parent=None)
    _prepare_stopped_session(tmp_path, runner, team_file, "research@x1", parent="research@x3")

    with runtime_caller(runner, "research@x1"):
        submission = tools.submit_result(
            {
                "commit": commit,
                "result_refs": ["result.md"],
                "evidence_refs": ["result.md"],
                "completion": "Child submission",
            },
            cwd=tmp_path,
        ).document

    _simulate_preexisting_retired_member(tmp_path, runner, team_file, "research@x1")
    (tmp_path / "worktrees/research/child.log").write_text("child check\n", encoding="utf-8")

    # Non-parents (Main, sibling, retired member itself) must be refused authority-denied.
    for unauthorized in (None, "research@x2", "research@x1"):
        with runtime_caller(runner, unauthorized):
            with pytest.raises(RunnerError) as decision_error:
                tools.decide_result(
                    {
                        "submission_id": submission["event_id"],
                        "commit": commit,
                        "decision": decision,
                        "reason": "Unauthorized decision.",
                        "evidence_refs": submission["evidence_refs"],
                    },
                    cwd=tmp_path,
                )
            assert decision_error.value.code == "authority-denied"
            with pytest.raises(RunnerError) as retain_error:
                tools.retain_evidence(
                    {"submission_id": submission["event_id"], "evidence_refs": ["child.log"]},
                    cwd=tmp_path,
                )
            assert retain_error.value.code == "authority-denied"

    # Direct parent research@x3 can retain evidence and decide the retired child's submission.
    with runtime_caller(runner, "research@x3"):
        retained = tools.retain_evidence(
            {"submission_id": submission["event_id"], "evidence_refs": ["child.log"]},
            cwd=tmp_path,
        ).document
        decided = tools.decide_result(
            {
                "submission_id": submission["event_id"],
                "commit": commit,
                "decision": decision,
                "reason": "Direct parent assessment.",
                "evidence_refs": retained["evidence_refs"],
            },
            cwd=tmp_path,
        ).document

    assert decided["alias"] == "research@x3"
    assert decided["decision"] == decision


def test_retired_member_security_boundaries_and_forged_records_refused(tmp_path: Path) -> None:
    """Retired members keep all prohibitions; stale teams and forged records get authority-denied."""
    runner, team_file, commit = result_project(tmp_path)
    _enable_project_roles(tmp_path)
    state = tmp_path / "state"
    main_1 = {"runtime": "codex", "session": "main-session-1"}
    outsider = {"runtime": "codex", "session": "unrelated-main"}
    claim_main(runner, main_1, "codex:SessionStart:startup")
    _prepare_stopped_session(
        tmp_path, runner, team_file, "research@x1", parent=None, parent_connection=main_1,
    )

    with runtime_caller(runner, "research@x1"):
        submission = tools.submit_result(
            {
                "commit": commit,
                "result_refs": ["result.md"],
                "evidence_refs": ["result.md"],
                "completion": "Initial work",
            },
            cwd=tmp_path,
        ).document

    mapping, retained_dir = _simulate_preexisting_retired_member(
        tmp_path, runner, team_file, "research@x1",
    )

    # Retired member remains forbidden from submit, report, register-member, and send/resume.
    with runtime_caller(runner, "research@x1"):
        with pytest.raises(RunnerError) as err:
            require_task_authority(state, runner, "148", "research@x1", "submit")
        assert err.value.code == "authority-denied"
        with pytest.raises(RunnerError) as err:
            tools.submit_result(
                {
                    "commit": commit,
                    "result_refs": ["result.md"],
                    "evidence_refs": ["result.md"],
                    "completion": "Late submit",
                },
                cwd=tmp_path,
            )
        assert err.value.code == "authority-denied"

    with runtime_caller(runner, None):
        with pytest.raises(RunnerError) as err:
            require_task_authority(state, runner, "148", "research@x1", "register-member")
        assert err.value.code == "authority-denied"
        with pytest.raises(RunnerError) as err:
            continue_member("research@x1", "Resume work", tmp_path)
        assert err.value.code == "session-retired"

    # Unrelated native caller cannot claim Main continuity.
    with runtime_caller(runner, NativeCaller(outsider["session"], outsider)):
        with pytest.raises(RunnerError) as err:
            tools.decide_result(
                {
                    "submission_id": submission["event_id"],
                    "commit": commit,
                    "decision": "accepted",
                    "reason": "Outsider attempt.",
                    "evidence_refs": submission["evidence_refs"],
                },
                cwd=tmp_path,
            )
        assert err.value.code == "authority-denied"

    # Forged retired session.yml for an alias with no Worldline provenance is refused.
    forged_alias = "research@x9"
    forged_dir = runner / "sessions" / forged_alias
    forged_dir.mkdir(parents=True)
    forged_mapping = {**mapping, "alias": forged_alias, "session": "forged-session"}
    (forged_dir / "session.yml").write_text(
        yaml.safe_dump({"alias": forged_alias, "retirement": {"member": "first", "mapping": forged_mapping}}),
        encoding="utf-8",
    )
    with runtime_caller(runner, None):
        with pytest.raises(RunnerError) as err:
            require_task_authority(state, runner, "148", forged_alias, "accept")
        assert err.value.code == "authority-denied"

    # Forged alias mismatch inside retirement["mapping"] is refused.
    tampered_record = yaml.safe_load((retained_dir / "session.yml").read_text(encoding="utf-8"))
    original_bytes = (retained_dir / "session.yml").read_bytes()
    tampered_record["retirement"]["mapping"]["alias"] = "research@x2"
    (retained_dir / "session.yml").write_text(yaml.safe_dump(tampered_record), encoding="utf-8")
    with runtime_caller(runner, None):
        with pytest.raises(RunnerError) as err:
            tools.decide_result(
                {
                    "submission_id": submission["event_id"],
                    "commit": commit,
                    "decision": "accepted",
                    "reason": "Tampered mapping.",
                    "evidence_refs": submission["evidence_refs"],
                },
                cwd=tmp_path,
            )
        assert err.value.code == "authority-denied"
    (retained_dir / "session.yml").write_bytes(original_bytes)

    # Stale team generation (active_team_ordinal == 2 while retired mapping is team 1) is refused.
    task_yml_path = team_file.parent.parent.parent / "task.yml"
    original_task_bytes = task_yml_path.read_bytes()
    team2_dir = team_file.parent.parent / "2"
    team2_dir.mkdir()
    team2_doc = read_team(team_file)
    team2_doc["team_ordinal"] = 2
    (team2_dir / "team.yml").write_text(yaml.safe_dump(team2_doc), encoding="utf-8")
    task_doc = yaml.safe_load(original_task_bytes.decode("utf-8"))
    task_doc["active_team_ordinal"] = 2
    task_yml_path.write_text(yaml.safe_dump(task_doc), encoding="utf-8")
    assert owned_root_undecided_results(tmp_path, main_1) == []
    with runtime_caller(runner, None):
        with pytest.raises(RunnerError) as err:
            require_task_authority(state, runner, "148", "research@x1", "accept")
        assert err.value.code == "authority-denied"
    task_yml_path.write_bytes(original_task_bytes)

    # Retired Team (team["status"] != "active") refuses authority/retain/decide and is omitted from undecided roots.
    team_doc = read_team(team_file)
    team_doc["status"] = "retiring"
    team_doc["retired_by"] = "main"
    team_doc["retirement_event_id"] = submission["event_id"]
    team_file.write_text(yaml.safe_dump(team_doc), encoding="utf-8")
    assert owned_root_undecided_results(tmp_path, main_1) == []
    (tmp_path / "worktrees/research/late.log").write_text("late\n", encoding="utf-8")
    with runtime_caller(runner, None):
        with pytest.raises(RunnerError) as err:
            require_task_authority(state, runner, "148", "research@x1", "accept")
        assert err.value.code == "authority-denied"
        with pytest.raises(RunnerError) as err:
            tools.retain_evidence(
                {"submission_id": submission["event_id"], "evidence_refs": ["late.log"]},
                cwd=tmp_path,
            )
        assert err.value.code == "authority-denied"
        with pytest.raises(ValueError, match="stopped starting new work"):
            tools.decide_result(
                {
                    "submission_id": submission["event_id"],
                    "commit": commit,
                    "decision": "accepted",
                    "reason": "Retired team attempt.",
                    "evidence_refs": submission["evidence_refs"],
                },
                cwd=tmp_path,
            )


def test_retire_and_replace_refuse_undecided_submission_self_and_descendant(tmp_path: Path) -> None:
    """retire and replace refuse undecided submissions for self or descendants before dialogs and under lock."""
    runner, team_file, commit = result_project(tmp_path)
    batch_file = _enable_project_roles(tmp_path)
    _prepare_stopped_session(
        tmp_path, runner, team_file, "research@x3", parent=None, batch_file=batch_file, role="analyst",
    )
    _prepare_stopped_session(
        tmp_path, runner, team_file, "research@x1", parent="research@x3", batch_file=batch_file,
    )

    with runtime_caller(runner, "research@x1"):
        submission = tools.submit_result(
            {
                "commit": commit,
                "result_refs": ["result.md"],
                "evidence_refs": ["result.md"],
                "completion": "Awaiting parent decision",
            },
            cwd=tmp_path,
        ).document
    submission_id = submission["event_id"]
    before_child_mapping = (runner / "sessions/research@x1/mapping.yml").read_bytes()
    before_parent_mapping = (runner / "sessions/research@x3/mapping.yml").read_bytes()

    # Direct parent cannot retire or replace the submitting child while submission is undecided.
    with runtime_caller(runner, "research@x3"):
        with pytest.raises(RunnerError) as err:
            retire_session("research@x1", tmp_path)
        assert err.value.code == "undecided-submission"
        assert "research@x1" in err.value.message
        assert "148" in err.value.message
        assert submission_id in err.value.message
        assert "decide_result" in err.value.message

        with pytest.raises(RunnerError) as err:
            replace_session("research@x1", None, (submission_id,), tmp_path)
        assert err.value.code == "undecided-submission"
        assert submission_id in err.value.message

    # Non-direct-owner (Main) attempting to retire child is refused BEFORE any review dialog runs.
    reviewed: list[dict[str, Any]] = []
    with runtime_caller(runner, None), recovery_review(lambda proposal: reviewed.append(proposal) or {"decision": "accept"}):
        with pytest.raises(RunnerError) as err:
            preview_retirement_proposal("research@x1", tmp_path)
        assert err.value.code == "undecided-submission"
        with pytest.raises(RunnerError) as err:
            retire_session("research@x1", tmp_path)
        assert err.value.code == "undecided-submission"
    assert reviewed == []

    # Main cannot retire or replace the ancestor Leader while its descendant holds an undecided submission.
    with runtime_caller(runner, None):
        with pytest.raises(RunnerError) as err:
            retire_session("research@x3", tmp_path)
        assert err.value.code == "undecided-submission"
        assert "research@x3" in err.value.message
        assert "research@x1" in err.value.message
        assert "148" in err.value.message
        assert submission_id in err.value.message

        with pytest.raises(RunnerError) as err:
            replace_session("research@x3", None, (submission_id,), tmp_path)
        assert err.value.code == "undecided-submission"
        assert submission_id in err.value.message

    # Lock-protected retire_stopped_session also enforces the undecided-submission guard.
    project = discover_project(tmp_path, require_clean_integration=False)
    with pytest.raises(RunnerError) as err:
        retire_stopped_session(project, "research@x1")
    assert err.value.code == "undecided-submission"
    with pytest.raises(RunnerError) as err:
        retire_stopped_session(project, "research@x3")
    assert err.value.code == "undecided-submission"

    # Nothing was mutated by any refused call.
    assert (runner / "sessions/research@x1/mapping.yml").read_bytes() == before_child_mapping
    assert (runner / "sessions/research@x3/mapping.yml").read_bytes() == before_parent_mapping
    assert read_team(team_file)["members"]["first"]["session_ref"] == "research@x1"
    assert read_team(team_file)["members"]["third"]["session_ref"] == "research@x3"


@pytest.mark.parametrize("decision", ["accepted", "rejected"])
def test_retire_succeeds_after_decide_result(tmp_path: Path, decision: str) -> None:
    """Once the direct parent records decide_result, retiring the member succeeds."""
    runner, team_file, commit = result_project(tmp_path)
    batch_file = _enable_project_roles(tmp_path)
    _prepare_stopped_session(
        tmp_path, runner, team_file, "research@x1", parent=None, batch_file=batch_file,
    )

    with runtime_caller(runner, "research@x1"):
        submission = tools.submit_result(
            {
                "commit": commit,
                "result_refs": ["result.md"],
                "evidence_refs": ["result.md"],
                "completion": "Ready for review",
            },
            cwd=tmp_path,
        ).document

    with runtime_caller(runner, None):
        with pytest.raises(RunnerError) as err:
            retire_session("research@x1", tmp_path)
        assert err.value.code == "undecided-submission"

        tools.decide_result(
            {
                "submission_id": submission["event_id"],
                "commit": commit,
                "decision": decision,
                "reason": "Decision recorded before retire.",
                "evidence_refs": submission["evidence_refs"],
            },
            cwd=tmp_path,
        )
        retired = retire_session("research@x1", tmp_path)

    assert retired["retire_status"] == "retired"
    assert retired["alias"] == "research@x1"
    assert not (runner / "sessions/research@x1").exists()
    assert (team_file.parent / "traces/research@x1/runner/session.yml").is_file()
    assert read_team(team_file)["members"]["first"]["session_ref"] is None
