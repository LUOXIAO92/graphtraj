from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from conftest import PROJECT_ROOT, InstalledCommands, run_process


def _configure_project(project: Path) -> Path:
    state = project / ".graphtraj" / "operator-state"
    config = project / ".graphtraj" / "config.yml"
    config.parent.mkdir()
    config.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "paths": {
                    "project_root": ".",
                    "docs": "docs",
                    "agent_worktrees": ".graphtraj/worktrees",
                    "state": ".graphtraj/operator-state",
                },
                "agent_runner": {"dispatch_depth": 1, "max_concurrency": 2},
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    state.mkdir()
    return state


def _event_file(project: Path, name: str, event: object) -> Path:
    path = project / name
    path.write_text(yaml.safe_dump(event, sort_keys=False), encoding="utf-8")
    return path


def _worldline(
    commands: InstalledCommands,
    project: Path,
    *arguments: str,
    timezone: str = "Asia/Tokyo",
):
    environment = os.environ.copy()
    environment["TZ"] = timezone
    return run_process(
        [str(commands.product), "worldline", *arguments],
        cwd=project,
        env=environment,
    )


def test_installed_command_appends_reads_and_renders_project_worldline(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
) -> None:
    project = temporary_git_repository
    state = _configure_project(project)
    evidence = project / "evidence" / "candidate.txt"
    evidence.parent.mkdir()
    evidence.write_text("candidate\n", encoding="utf-8")
    first_file = _event_file(
        project,
        "first.yml",
        {
            "event": "user-decision",
            "caused_by_event_ids": [],
            "evidence_refs": [],
            "decision": "Use the candidate.",
        },
    )

    first_result = _worldline(
        installed_commands, project, "append", "--event-file", str(first_file)
    )

    assert first_result.returncode == 0, first_result.stderr
    first = yaml.safe_load(first_result.stdout)
    assert re.fullmatch(
        r"\d{8}T\d{6}\.\d{6}\+0900(?:-\d+)?", first["event_id"]
    )
    assert re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}\+09:00",
        first["captured_at"],
    )
    second_file = _event_file(
        project,
        "second.yml",
        {
            "event": "candidate-recorded",
            "caused_by_event_ids": [first["event_id"]],
            "evidence_refs": ["evidence/candidate.txt"],
            "candidate_commit": "a" * 40,
        },
    )
    second_result = _worldline(
        installed_commands,
        project,
        "append",
        "--event-file",
        str(second_file),
        timezone="America/Los_Angeles",
    )

    assert second_result.returncode == 0, second_result.stderr
    second = yaml.safe_load(second_result.stdout)
    assert re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}-(?:07|08):00",
        second["captured_at"],
    )
    read_result = _worldline(installed_commands, project, "read")
    assert read_result.returncode == 0, read_result.stderr
    stored = [json.loads(line) for line in read_result.stdout.splitlines()]
    assert len(stored) == 2
    assert set(first) == {"event_id", "captured_at", "event"}
    assert set(second) == {"event_id", "captured_at", "event"}
    assert {key: stored[0][key] for key in first} == first
    assert {key: stored[1][key] for key in second} == second
    assert stored[0]["decision"] == "Use the candidate."
    assert stored[1]["candidate_commit"] == "a" * 40
    render_result = _worldline(installed_commands, project, "render")
    assert render_result.returncode == 0, render_result.stderr
    assert yaml.safe_load(render_result.stdout) == {"trajectory": stored}
    assert not (state / "ledger.yml").exists()
    assert not (state / "dag.md").exists()
    shard_contents = {
        path: path.read_bytes() for path in (state / "worldline").glob("*.jsonl")
    }
    evidence.unlink()
    read_after_removal = _worldline(installed_commands, project, "read")
    assert read_after_removal.returncode == 0, read_after_removal.stderr
    assert [json.loads(line) for line in read_after_removal.stdout.splitlines()] == stored
    assert _worldline(installed_commands, project, "render").returncode == 0
    new_evidence = project / "evidence" / "new-candidate.txt"
    new_evidence.write_text("new candidate\n", encoding="utf-8")
    third_file = _event_file(
        project,
        "third.yml",
        {
            "event": "candidate-recorded",
            "caused_by_event_ids": [second["event_id"]],
            "evidence_refs": ["evidence/new-candidate.txt"],
            "candidate_commit": "b" * 40,
        },
    )

    third_result = _worldline(
        installed_commands, project, "append", "--event-file", str(third_file)
    )

    assert third_result.returncode == 0, third_result.stderr
    assert all(
        path.read_bytes().startswith(contents)
        for path, contents in shard_contents.items()
    )


@pytest.mark.parametrize(
    "event",
    [
        {
            "event": "candidate-recorded",
            "caused_by_event_ids": ["missing-event"],
            "evidence_refs": [],
        },
        {
            "event": "candidate-recorded",
            "caused_by_event_ids": [],
            "evidence_refs": ["evidence/missing.txt"],
        },
        {
            "event": "candidate-recorded",
            "caused_by_event_ids": [],
            "evidence_refs": [],
            "captured_at": "2026-09-05T12:00:00+09:00",
        },
        {"event": "Not a plain event", "caused_by_event_ids": [], "evidence_refs": []},
        [],
    ],
)
def test_invalid_event_is_rejected_without_append(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    event: object,
) -> None:
    project = temporary_git_repository
    state = _configure_project(project)
    event_file = _event_file(project, "event.yml", event)

    result = _worldline(
        installed_commands, project, "append", "--event-file", str(event_file)
    )

    # Task 210: input that violates the shared-tool schema is a CLI usage error.
    assert result.returncode == (2 if not isinstance(event, dict) else 1)
    assert not tuple((state / "worldline").glob("*.jsonl"))


@pytest.mark.parametrize(
    "event",
    [
        "synchronization",
        "unchanged-polling",
        "heartbeat",
        "no-op-retry",
        "projection-regeneration",
        "repeated-read",
    ],
)
def test_operation_without_a_new_fact_creates_no_event(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
    event: str,
) -> None:
    project = temporary_git_repository
    state = _configure_project(project)
    event_file = _event_file(
        project,
        "event.yml",
        {"event": event, "caused_by_event_ids": [], "evidence_refs": []},
    )

    result = _worldline(
        installed_commands, project, "append", "--event-file", str(event_file)
    )

    assert result.returncode == 1
    assert not tuple((state / "worldline").glob("*.jsonl"))


def test_installed_command_rolls_200_events_into_a_new_immutable_shard(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
) -> None:
    project = temporary_git_repository
    state = _configure_project(project)
    event_file = project / "event.yml"
    predecessor: str | None = None

    for number in range(201):
        event_file.write_text(
            yaml.safe_dump(
                {
                    "event": "fact-recorded",
                    "caused_by_event_ids": [predecessor] if predecessor else [],
                    "evidence_refs": [],
                    "number": number,
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        timezone = "Asia/Tokyo" if number < 200 else "America/Los_Angeles"
        result = _worldline(
            installed_commands,
            project,
            "append",
            "--event-file",
            str(event_file),
            timezone=timezone,
        )
        assert result.returncode == 0, result.stderr
        predecessor = yaml.safe_load(result.stdout)["event_id"]

    shards = tuple((state / "worldline").glob("*.jsonl"))
    assert len(shards) == 2
    shard_lengths = sorted(
        len(path.read_text(encoding="utf-8").splitlines()) for path in shards
    )
    assert shard_lengths == [1, 200]
    full_shard = next(
        path
        for path in shards
        if len(path.read_text(encoding="utf-8").splitlines()) == 200
    )
    full_contents = full_shard.read_bytes()
    read_result = _worldline(installed_commands, project, "read")
    assert read_result.returncode == 0, read_result.stderr
    assert len(read_result.stdout.splitlines()) == 201
    assert full_shard.read_bytes() == full_contents
    assert json.loads(read_result.stdout.splitlines()[-1])["number"] == 200
    assert sorted(shards)[0] != full_shard


def test_malformed_retained_history_prevents_an_append(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
) -> None:
    project = temporary_git_repository
    state = _configure_project(project)
    event_file = _event_file(
        project,
        "event.yml",
        {
            "event": "fact-recorded",
            "caused_by_event_ids": [],
            "evidence_refs": [],
            "fact": "first",
        },
    )
    first = _worldline(
        installed_commands, project, "append", "--event-file", str(event_file)
    )
    assert first.returncode == 0, first.stderr
    shard = next((state / "worldline").glob("*.jsonl"))
    malformed = json.loads(shard.read_text(encoding="utf-8"))
    malformed["captured_at"] = malformed["captured_at"].replace(".000000", "")
    if malformed["captured_at"] == yaml.safe_load(first.stdout)["captured_at"]:
        malformed["captured_at"] = "2026-09-05T12:00:00+09:00"
    shard.write_text(json.dumps(malformed) + "\n", encoding="utf-8")
    before = shard.read_bytes()

    result = _worldline(
        installed_commands, project, "append", "--event-file", str(event_file)
    )

    assert result.returncode == 1
    assert shard.read_bytes() == before


def test_same_instant_offset_collisions_keep_causal_order_across_shards(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(PROJECT_ROOT / "src"))
    monkeypatch.chdir(tmp_path)
    state = _configure_project(tmp_path)
    from graphtraj.interfaces.cli.graphtraj import main
    from graphtraj.graph import delivery_worldline

    instant = datetime(2026, 1, 1, tzinfo=timezone.utc)

    captured_times = iter(
        instant.astimezone(timezone(timedelta(hours=9 if number % 2 == 0 else -8)))
        for number in range(201)
    )
    monkeypatch.setattr(delivery_worldline, "_capture_time", lambda: next(captured_times))
    event_file = tmp_path / "event.yml"
    predecessor: str | None = None
    event_ids = []
    for number in range(201):
        event_file.write_text(
            yaml.safe_dump(
                {
                    "event": "fact-recorded",
                    "caused_by_event_ids": [predecessor] if predecessor else [],
                    "evidence_refs": [],
                    "number": number,
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        result = CliRunner().invoke(
            main, ["worldline", "append", "--event-file", str(event_file)]
        )
        assert result.exit_code == 0, result.output
        predecessor = yaml.safe_load(result.output)["event_id"]
        event_ids.append(predecessor)

    assert event_ids[0] == "20260101T090000.000000+0900"
    assert event_ids[1] == "20251231T160000.000000-0800-1"
    assert event_ids[200] == "20260101T090000.000000+0900-200"
    shards = tuple((state / "worldline").glob("*.jsonl"))
    assert {path.stem for path in shards} == {event_ids[0], event_ids[200]}
    assert sorted(
        len(path.read_text(encoding="utf-8").splitlines()) for path in shards
    ) == [1, 200]
    read_result = CliRunner().invoke(main, ["worldline", "read"])
    assert read_result.exit_code == 0, read_result.output
    events = [json.loads(line) for line in read_result.output.splitlines()]
    assert [event["number"] for event in events] == list(range(201))
    assert events[200]["caused_by_event_ids"] == [events[199]["event_id"]]


@pytest.mark.parametrize("cause", ["later", "unknown"])
def test_reading_refuses_a_retained_cause_that_no_earlier_event_has(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cause: str,
) -> None:
    """A stored event may cite only events before it, as the per-event check did before 501."""
    monkeypatch.syspath_prepend(str(PROJECT_ROOT / "src"))
    from graphtraj.graph.delivery_worldline import append_project_worldline_event, read_worldline

    state = tmp_path / "state"
    first = append_project_worldline_event(
        state, tmp_path, {"event": "fact-recorded", "caused_by_event_ids": [], "evidence_refs": []})
    second = append_project_worldline_event(
        state, tmp_path, {"event": "fact-recorded", "caused_by_event_ids": [first["event_id"]], "evidence_refs": []})
    assert [event["event_id"] for event in read_worldline(state)] == [first["event_id"], second["event_id"]]
    shard = state / "worldline" / (first["event_id"] + ".jsonl")
    records = [json.loads(line) for line in shard.read_text(encoding="utf-8").splitlines()]
    records[0]["caused_by_event_ids"] = [second["event_id"] if cause == "later" else "20200101T000000.000000+0000"]
    _write_shard(state / "worldline", records)

    with pytest.raises(ValueError, match="causal predecessor does not exist"):
        read_worldline(state)


def _migration_script() -> Path:
    return PROJECT_ROOT / "scripts" / "migrate_worldline_event_field.py"


def _write_shard(worldline: Path, records: list[dict]) -> Path:
    shard = worldline / (records[0]["event_id"] + ".jsonl")
    shard.write_text(
        "".join(
            json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
            for record in records
        ),
        encoding="utf-8",
    )
    return shard


def _run_migration(worldline: Path, cwd: Path):
    return run_process(
        [sys.executable, str(_migration_script()), str(worldline)], cwd=cwd
    )


def test_one_time_migration_renames_only_the_top_level_kind_key(
    installed_commands: InstalledCommands,
    temporary_git_repository: Path,
) -> None:
    project = temporary_git_repository
    state = _configure_project(project)
    worldline = state / "worldline"
    worldline.mkdir()
    record = {
        "event_id": "20260101T000000.000000+0900",
        "captured_at": "2026-01-01T00:00:00.000000+09:00",
        "kind": "user-decision",
        "caused_by_event_ids": [],
        "evidence_refs": [],
        "decision": "Use the candidate.",
        "policy": {"kind": "budget", "limit": 1},
    }
    shard = _write_shard(worldline, [record])
    original = shard.read_bytes()

    migrated = _run_migration(worldline, project)
    assert migrated.returncode == 0, migrated.stderr

    rewritten = json.loads(shard.read_text(encoding="utf-8"))
    assert rewritten["event"] == "user-decision"
    assert "kind" not in rewritten
    assert rewritten["policy"] == {"kind": "budget", "limit": 1}
    assert {key: value for key, value in rewritten.items() if key != "event"} == {
        key: value for key, value in record.items() if key != "kind"
    }
    assert shard.read_bytes() != original

    read = _worldline(installed_commands, project, "read")
    assert read.returncode == 0, read.stderr
    assert json.loads(read.stdout)["event"] == "user-decision"
    assert _worldline(installed_commands, project, "render").returncode == 0

    new_event = _event_file(
        project,
        "new-event.yml",
        {
            "event": "candidate-recorded",
            "caused_by_event_ids": ["20260101T000000.000000+0900"],
            "evidence_refs": [],
            "candidate_commit": "a" * 40,
        },
    )
    appended = _worldline(
        installed_commands, project, "append", "--event-file", str(new_event)
    )
    assert appended.returncode == 0, appended.stderr

    settled = shard.read_bytes()
    for line in settled.decode("utf-8").splitlines():
        assert "kind" not in json.loads(line)
        assert "event" in json.loads(line)

    again = _run_migration(worldline, project)
    assert again.returncode == 0, again.stderr
    assert shard.read_bytes() == settled


def test_migration_refuses_a_record_with_both_keys(tmp_path: Path) -> None:
    worldline = tmp_path / "worldline"
    worldline.mkdir()
    record = {
        "event_id": "20260101T000000.000000+0900",
        "captured_at": "2026-01-01T00:00:00.000000+09:00",
        "kind": "user-decision",
        "event": "user-decision",
        "caused_by_event_ids": [],
        "evidence_refs": [],
    }
    shard = _write_shard(worldline, [record])
    before = shard.read_bytes()

    result = _run_migration(worldline, tmp_path)
    assert result.returncode == 1
    assert shard.read_bytes() == before
