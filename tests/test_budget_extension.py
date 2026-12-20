"""Behavior tests for increment-based budget extension and opt-in budget approval."""

from __future__ import annotations

import math
import stat
from pathlib import Path
from uuid import uuid4

import pytest
import yaml

from graphtraj import file_lock
from graphtraj.configuration.project_configuration import (
    ProjectConfigurationError,
    default_configuration_content,
    load_project_configuration,
    render_configuration_content,
    update_configuration_backup,
)
from graphtraj.execution import approved_recovery, budget_extension
from graphtraj.execution.budget_extension import (
    budget_extension_input_errors,
    extend_task_budget,
    preview_budget_extension_proposal,
)
from graphtraj.execution.execution_budget import (
    read_execution_budget,
    split_execution_budget_front_matter,
)
from graphtraj.execution.runner_models import RunnerError
from graphtraj.execution.runner_status import runtime_caller
from graphtraj.graph.delivery_worldline import read_worldline
from graphtraj.graph.task_graph import read_graph, register_task
from graphtraj.runtimes.antigravity.review import REVIEWED_OPERATIONS, prepare_preapproval
from graphtraj.runtimes.runtime_adapter import recovery_review
from graphtraj.workspace.project_initialization import render_starter_agents_md
from test_approved_recovery import _recovery_target, invoke  # noqa: F401
from test_task_integration import accepted_task  # noqa: F401


@pytest.fixture
def target(accepted_task: tuple, monkeypatch: pytest.MonkeyPatch) -> tuple:
    """Use a real dispatched Task with the default config (no ``execution_budget`` section)."""
    root, _, state, _ = accepted_task
    result = _recovery_target(root, state, monkeypatch)
    cfg_path = root / ".graphtraj" / "config.yml"
    doc      = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    doc.pop("execution_budget", None)
    cfg_path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return result


def _set_require_budget_approval(root: Path, enabled: bool) -> None:
    """Toggle ``execution_budget.require_human_approval`` in ``config.yml``."""
    cfg_path = root / ".graphtraj" / "config.yml"
    doc      = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    doc["execution_budget"] = {"require_human_approval": enabled}
    cfg_path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")


def _make_pre_dispatch_project(
    tmp_path: Path,
    *,
    with_budget: bool = True,
    markdown_prose: str = "\n## Scope\n\nKeep this prose **exact** — 100% byte-for-byte.\n\n- Line 1\n- Line 2\n",
) -> tuple[Path, Path, str]:
    """Create a minimal Harness Project with one registered pre-dispatch Task."""
    root  = tmp_path / "proj"
    state = root / ".graphtraj" / "state"
    (root / ".graphtraj").mkdir(parents=True)
    (root / ".graphtraj" / "config.yml").write_text(
        default_configuration_content(root, root), encoding="utf-8",
    )
    (root / ".graphtraj" / "roles.yml").write_text(
        yaml.safe_dump(
            {
                "roles": {
                    "engineer": {"runtime": "codex", "model": "demo-model", "worktree_access": "write"},
                },
                "role_tree": {"engineer": {}},
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (root / ".graphtraj" / "config.yml").write_text(
        default_configuration_content(root, root)
        + "\ntask_graph:\n  exempt_tasks:\n    - '15'\n",
        encoding="utf-8",
    )

    if with_budget:
        body = (
            "---\n"
            "difficulty: medium\n"
            "difficulty_reason: Benchmark run requires steady wall time.\n"
            "execution_budget:\n"
            "  estimated_minutes:\n"
            "    implementation: 40\n"
            "    total: 60\n"
            "  planned_sessions:\n"
            "    engineer: 1\n"
            "  correction_rounds: 1\n"
            "  estimation_note: Initial benchmark estimate.\n"
            "  on_exceed: Inspect progress before extending.\n"
            "---\n"
            + markdown_prose
        )
    else:
        body = markdown_prose

    register_task(
        state,
        root,
        {
            "schema_version":       2,
            "task_id":              "15",
            "task_name":            "gpu-eval",
            "parent_id":            None,
            "disposition":          "active",
            "replaced_by":          [],
            "retirement_reason":    None,
            "source":               "docs/spec.md",
            "title":                "Run evaluation benchmark",
            "dependencies":         [],
            "dependency_artifacts": {},
            "body":                 body,
        },
    )
    return root, state, markdown_prose


# ---------------------------------------------------------------------------
# 1. Configuration parsing, validation & preservation (§2.1)
# ---------------------------------------------------------------------------

def test_execution_budget_configuration_defaults_validation_and_preservation(
    tmp_path: Path,
) -> None:
    """``execution_budget.require_human_approval`` defaults to False, validates strictly, and survives rewrites."""
    root     = tmp_path / "proj"
    cfg_path = root / ".graphtraj" / "config.yml"
    cfg_path.parent.mkdir(parents=True)

    # Default omitted -> False; render_configuration_content keeps byte-for-byte default.
    base_yaml = default_configuration_content(root, root)
    cfg_path.write_text(base_yaml, encoding="utf-8")
    assert load_project_configuration(root).require_budget_approval is False
    assert render_configuration_content(root, root) == base_yaml

    # Empty execution_budget mapping defaults to False.
    doc = yaml.safe_load(base_yaml)
    doc["execution_budget"] = {}
    cfg_path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    assert load_project_configuration(root).require_budget_approval is False

    # Explicit True via render_configuration_content round-trips and survives backup updates.
    rendered = render_configuration_content(root, root, require_budget_approval=True)
    cfg_path.write_text(rendered, encoding="utf-8")
    assert load_project_configuration(root).require_budget_approval is True

    changed = update_configuration_backup(
        cfg_path, root, backup_repository="example-org/example-repo",
    )
    assert changed is True
    reloaded = load_project_configuration(root)
    assert reloaded.require_budget_approval is True
    assert reloaded.backup_repository == "example-org/example-repo"

    # Invalid execution_budget shapes and values raise ProjectConfigurationError.
    for bad_section in (
        None,
        True,
        [],
        {"require_human_approval": "true"},
        {"require_human_approval": 1},
        {"require_human_approval": None},
        {"require_human_approval": False, "unknown_flag": True},
    ):
        bad_doc = {**yaml.safe_load(base_yaml), "execution_budget": bad_section}
        cfg_path.write_text(yaml.safe_dump(bad_doc, sort_keys=False), encoding="utf-8")
        with pytest.raises(ProjectConfigurationError):
            load_project_configuration(root)

    with pytest.raises(ProjectConfigurationError):
        render_configuration_content(root, root, require_budget_approval="yes")  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 2. approved_recovery default-off vs opt-in review (§2.1)
# ---------------------------------------------------------------------------

def test_approved_recovery_skips_review_by_default_and_reviews_when_enabled(
    target: tuple,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Default ``require_budget_approval=False`` bypasses popup while keeping authority & Worldline checks."""
    root, task, mapping, arguments = target
    reviewed: list[dict] = []

    def spy_review(proposal: dict, cwd: Path, runner: Path) -> dict:
        reviewed.append(proposal)
        return {"decision": "decline", "rationale": "blocked in test"}

    monkeypatch.setattr(approved_recovery, "review_proposal", spy_review)
    monkeypatch.setattr(
        approved_recovery,
        "_send_session_locked",
        lambda alias, *a, **k: {"alias": alias, "send_status": "sent"},
    )

    # Default config: preview returns None and execution applies without calling review_proposal.
    req = {**arguments, "additional_minutes": 10, "resume": False}
    assert approved_recovery.preview_recovery_proposal(req, root) is None
    result = invoke(root, req)
    assert result["recovery_status"] == "applied"
    assert reviewed == []
    budget = yaml.safe_load((task / "execution-budget.yml").read_text(encoding="utf-8"))
    assert budget["approved_minutes"] == 10

    # Child caller authority check still blocks even when require_budget_approval is False.
    runner = root / ".graphtraj" / "runner"
    with runtime_caller(runner, "other-child@e1"):
        with pytest.raises(RunnerError) as denied:
            approved_recovery.approved_recovery(req, root)
        assert denied.value.code == "authority-denied"

    # Opt-in require_human_approval=True restores native preview + review gating.
    _set_require_budget_approval(root, True)
    req2 = {**arguments, "additional_minutes": 5, "resume": False}
    assert approved_recovery.preview_recovery_proposal(req2, root) is not None
    with pytest.raises(RunnerError) as declined:
        invoke(root, req2)
    assert declined.value.code == "recovery-denied"
    assert len(reviewed) == 1
    assert yaml.safe_load((task / "execution-budget.yml").read_text(encoding="utf-8"))["approved_minutes"] == 10


# ---------------------------------------------------------------------------
# 3. Input validation, placeholder guardrail, & Main-only authority (§2.2)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("placeholder", [
    "timeout",
    "Timeout!!!",
    "Timed out.",
    "more time",
    "Need more time...",
    "extend",
    "extend-budget",
    "extend_budget",
    "Budget exceeded!",
    "continue",
    "超时",
    "加时",
    "续时",
    "延长预算....",
    "需要更多时间！",
    "继续",
    "short",
    "   ",
])
def test_placeholder_and_short_reasons_are_rejected_with_actionable_guidance(
    placeholder: str,
) -> None:
    """Bare placeholders (ignoring case/punctuation) and <8 char reasons fail validation."""
    errors = budget_extension_input_errors({
        "task_id":            "15",
        "additional_minutes": 20,
        "reason":             placeholder,
    })
    assert any(err["path"] == "arguments.reason" for err in errors)
    reason_msg = next(err["reason"] for err in errors if err["path"] == "arguments.reason")
    assert "status" in reason_msg and "session_reports" in reason_msg


def test_budget_extension_input_errors_validates_all_fields() -> None:
    """Stateless validator checks types, bounds, unknown keys, and event ID uniqueness."""
    assert budget_extension_input_errors("not-a-dict") == [
        {"path": "arguments", "reason": "must be an object"}
    ]

    bad_errors = budget_extension_input_errors({
        "task_id":             "abc",
        "additional_minutes":  0,
        "reason":              "Observed epoch 3/5 running; 2 epochs remain.",
        "caused_by_event_ids": ["evt-1", "evt-1"],
        "resume":              "yes",
        "extra_key":           123,
    })
    paths = {err["path"] for err in bad_errors}
    assert paths == {
        "arguments.task_id",
        "arguments.additional_minutes",
        "arguments.caused_by_event_ids",
        "arguments.resume",
        "arguments.extra_key",
    }

    for bad_minutes in (-5, True, False, math.inf, math.nan, "30"):
        errs = budget_extension_input_errors({
            "task_id":            "15",
            "additional_minutes": bad_minutes,
            "reason":             "Observed epoch 3/5 running; 2 epochs remain.",
        })
        assert any(err["path"] == "arguments.additional_minutes" for err in errs)

    assert budget_extension_input_errors({
        "task_id":             "15",
        "additional_minutes":  15.5,
        "reason":              "Observed GPU evaluation step 40/60 completing; 20 steps remain.",
        "caused_by_event_ids": [],
        "resume":              True,
    }) == []


def test_child_caller_is_denied_authority(target: tuple) -> None:
    """Bound child Agents receive ``authority-denied`` when calling ``extend_task_budget``."""
    root, _, mapping, _ = target
    runner = root / ".graphtraj" / "runner"
    with runtime_caller(runner, mapping["alias"]):
        with pytest.raises(RunnerError) as error:
            extend_task_budget(
                {
                    "task_id":            "83",
                    "additional_minutes": 15,
                    "reason":             "Observed active progress in test suite; 2 modules remain.",
                },
                cwd=root,
            )
        assert error.value.code == "authority-denied"
        assert "Only Main" in error.value.message


# ---------------------------------------------------------------------------
# 4. Mode 1: Live hot extension, concurrency safety, auto-resume, & opt-in gate
# ---------------------------------------------------------------------------

def test_live_hot_extension_without_popup_or_launch_lock_preserves_concurrent_writes(
    target: tuple,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Live extension succeeds under default config without touching launch.yml or failing stale."""
    root, task, mapping, _ = target
    runner       = root / ".graphtraj" / "runner"
    session_dir  = runner / "sessions" / mapping["alias"]
    budget_path  = task / "execution-budget.yml"
    review_calls = []

    monkeypatch.setattr(
        budget_extension,
        "review_proposal",
        lambda *a, **k: review_calls.append(a) or {"decision": "accept"},
    )

    # Simulate concurrent worker writes to notifications / stopping_checks / sessions.
    live_doc = yaml.safe_load(budget_path.read_text(encoding="utf-8"))
    live_doc["notifications"].append("elapsed_minutes:20")
    live_doc["stopping_checks"] = 2
    live_doc["sessions"]["engineer"] = live_doc["sessions"].get("engineer", 0) + 1
    live_doc["parent_notices"].append({
        "key":       "elapsed_minutes:20",
        "message":   "System notice: planned budget reached.",
        "delivered": False,
    })
    budget_path.write_text(yaml.safe_dump(live_doc, sort_keys=False), encoding="utf-8")

    # Hold an exclusive lock on the running Session's launch.yml to prove
    # resume=False hot extension NEVER locks or blocks on launch.yml.
    with (session_dir / "launch.yml").open("rb") as launch_lock:
        file_lock.flock(launch_lock, file_lock.LOCK_EX)
        result = extend_task_budget(
            {
                "task_id":            "83",
                "additional_minutes": 25,
                "reason":             "Observed live worker completing step 4/6 in status; 2 steps remain.",
                "resume":             False,
            },
            cwd=root,
        )

    assert review_calls == []
    assert result["task_id"] == "83"
    assert result["mode"] == "live"
    assert result["previous_approved_minutes"] == 0
    assert result["added_minutes"] == 25
    assert result["total_budget_minutes"] == result["initial_minutes"] + 25
    assert result["extension_count"] == 1
    assert result["stopped_cleared"] is False
    assert result["resumed_aliases"] == []
    assert result["event_id"]

    updated = yaml.safe_load(budget_path.read_text(encoding="utf-8"))
    assert updated["approved_minutes"] == 25
    assert updated["stopped"] is False
    assert "elapsed_minutes:20" in updated["notifications"]
    assert updated["stopping_checks"] == 2
    assert updated["sessions"]["engineer"] == live_doc["sessions"]["engineer"]
    assert len(updated["parent_notices"]) == len(live_doc["parent_notices"])

    events = read_worldline(task.parent.parent, root)
    recorded = next(e for e in events if e["event_id"] == result["event_id"])
    assert recorded["event"] == "task-budget-extended"
    assert recorded["mode"] == "live"
    assert recorded["additional_minutes"] == 25


def test_live_extension_resume_true_resumes_stopped_root_and_spares_running_root(
    target: tuple,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``resume=True`` clears stop.yml and sends continuation for stopped roots, leaving running roots untouched."""
    root, task, mapping, _ = target
    runner      = root / ".graphtraj" / "runner"
    session_dir = runner / "sessions" / mapping["alias"]
    budget_path = task / "execution-budget.yml"

    # Put the Task into a budget-stopped state with an active stop.yml on the root Session.
    budget_doc = yaml.safe_load(budget_path.read_text(encoding="utf-8"))
    budget_doc["stopped"] = True
    budget_doc["started_at"] = budget_extension.time.time() - 86400
    budget_doc["allowance_minutes"] = 0
    budget_path.write_text(yaml.safe_dump(budget_doc, sort_keys=False), encoding="utf-8")

    stop_file = session_dir / "stop.yml"
    stop_file.write_text(yaml.safe_dump({"alias": mapping["alias"], "kind": "budget"}), encoding="utf-8")
    (session_dir / "execution.yml").write_text("outcome: completed\nbudget_stopped: true\n", encoding="utf-8")

    # Ensure team.yml status is active so active-team root lookup finds this root.
    team_path = task / "teams" / str(mapping["team_generation"]) / "team.yml"
    team_doc  = yaml.safe_load(team_path.read_text(encoding="utf-8"))
    team_doc["status"] = "active"
    team_path.write_text(yaml.safe_dump(team_doc, sort_keys=False), encoding="utf-8")

    sent: list[tuple[str, str]] = []

    def fake_send(alias: str, instruction: str, *args: object, **kwargs: object) -> dict:
        sent.append((alias, instruction))
        assert kwargs.get("require_budget_permission") is True
        return {"alias": alias, "session": mapping["session"], "send_status": "sent"}

    monkeypatch.setattr(budget_extension, "_send_session", fake_send)

    reason = "Observed training checkpoint saved at epoch 8/10; 2 epochs remain."
    result = extend_task_budget(
        {
            "task_id":            "83",
            "additional_minutes": 15,
            "reason":             reason,
            "resume":             True,
        },
        cwd=root,
    )

    assert result["stopped_cleared"] is True
    assert result["resumed_aliases"] == [mapping["alias"]]
    assert result["already_running_aliases"] == []
    assert len(sent) == 1
    assert sent[0][0] == mapping["alias"]
    assert sent[0][1] == (
        f"Task execution budget extended by +15 minutes ({reason}). "
        "Continue within the accepted Task scope."
    )
    assert yaml.safe_load(stop_file.read_text(encoding="utf-8"))["resumed"] is True
    after_budget = yaml.safe_load(budget_path.read_text(encoding="utf-8"))
    assert after_budget["stopped"] is False
    assert after_budget["approved_minutes"] == 15
    assert "approved_window_started_at" in after_budget

    # Now simulate the root Session already running: resume=True must NOT disturb it.
    sent.clear()
    monkeypatch.setattr(
        budget_extension,
        "owning_execution",
        lambda alias, sdir, m: {"activity": "running", "session": m["session"]},
    )
    result2 = extend_task_budget(
        {
            "task_id":            "83",
            "additional_minutes": 10,
            "reason":             "Observed active worker progressing through epoch 9/10; 1 epoch remains.",
            "resume":             True,
        },
        cwd=root,
    )
    assert result2["resumed_aliases"] == []
    assert result2["already_running_aliases"] == [mapping["alias"]]
    assert result2["extension_count"] == 2
    assert sent == []


def test_opt_in_budget_approval_gates_live_extension_and_antigravity_pretooluse_tolerates_worker_notices(
    target: tuple,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When ``require_human_approval=True``, live extension reviews via PreToolUse without false stale on notices."""
    root, task, _, _ = target
    budget_path      = task / "execution-budget.yml"
    args             = {
        "task_id":            "83",
        "additional_minutes": 20,
        "reason":             "Observed worker passing integration suite part 1/2; part 2 remains.",
        "resume":             False,
    }
    req = {"action": "execute", "feature": "task_extend_budget", "arguments": args}

    assert ("tasks", "task_extend_budget") in REVIEWED_OPERATIONS

    # Default False -> preview and prepare_preapproval return None.
    assert preview_budget_extension_proposal(args, root) is None
    assert prepare_preapproval(root, root, str(uuid4()), "tasks", req) is None

    # Enable require_human_approval=True -> preview and prepare_preapproval build proposal.
    _set_require_budget_approval(root, True)
    proposal = preview_budget_extension_proposal(args, root)
    assert proposal is not None
    assert proposal["before"]["approved_minutes"] == 0
    assert proposal["after"]["approved_minutes"] == 20

    preapproval = prepare_preapproval(root, root, str(uuid4()), "tasks", req)
    assert preapproval is not None
    assert "20" in preapproval["reason"]

    # Decline leaves execution-budget.yml untouched.
    before_bytes = budget_path.read_bytes()
    with recovery_review(lambda p: {"decision": "decline", "rationale": "Hold budget"}):
        with pytest.raises(RunnerError) as declined:
            extend_task_budget(args, cwd=root)
    assert declined.value.code == "recovery-denied"
    assert "Hold budget" in declined.value.message
    assert budget_path.read_bytes() == before_bytes

    # Concurrent worker notification write between PreToolUse and tools/call does NOT
    # alter the reviewed proposal snapshot and survives the live extension intact!
    live_doc = yaml.safe_load(budget_path.read_text(encoding="utf-8"))
    live_doc["notifications"].append("additional_allowance:4")
    live_doc["stopping_checks"] = 5
    budget_path.write_text(yaml.safe_dump(live_doc, sort_keys=False), encoding="utf-8")

    from graphtraj.runtimes.antigravity.review import proposal_snapshot

    def accept_matching_snapshot(live_proposal: dict) -> dict:
        assert proposal_snapshot(live_proposal) == preapproval["proposal"]
        return {"decision": "accept"}

    with recovery_review(accept_matching_snapshot):
        result = extend_task_budget(args, cwd=root)

    assert result["total_budget_minutes"] == result["initial_minutes"] + 20
    final_doc = yaml.safe_load(budget_path.read_text(encoding="utf-8"))
    assert final_doc["approved_minutes"] == 20
    assert "additional_allowance:4" in final_doc["notifications"]
    assert final_doc["stopping_checks"] == 5


def test_extension_count_combines_budget_extensions_and_positive_recoveries(
    target: tuple,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``extension_count`` counts ``task-budget-extended`` plus positive-minute ``recovery-applied`` events."""
    root, task, _, arguments = target
    monkeypatch.setattr(
        approved_recovery,
        "_send_session_locked",
        lambda alias, *a, **k: {"alias": alias, "send_status": "sent"},
    )

    # 1. Zero-minute recovery does NOT increment extension_count.
    zero = invoke(root, {**arguments, "additional_minutes": 0, "resume": False})
    assert zero["recovery_status"] == "applied"

    # 2. Positive-minute recovery DOES increment extension_count (1).
    pos = invoke(root, {**arguments, "additional_minutes": 5, "resume": False})
    assert pos["recovery_status"] == "applied"

    # 3. First task_extend_budget observes 1 prior positive recovery -> extension_count == 2.
    ext1 = extend_task_budget(
        {
            "task_id":            "83",
            "additional_minutes": 10,
            "reason":             "Observed verification step 2/4 finished; 2 steps remain.",
        },
        cwd=root,
    )
    assert ext1["extension_count"] == 2
    assert ext1["previous_approved_minutes"] == 5
    assert ext1["total_budget_minutes"] == ext1["initial_minutes"] + 15

    # 4. Second task_extend_budget -> extension_count == 3.
    ext2 = extend_task_budget(
        {
            "task_id":            "83",
            "additional_minutes": 5,
            "reason":             "Observed verification step 3/4 finished; 1 step remains.",
        },
        cwd=root,
    )
    assert ext2["extension_count"] == 3
    assert ext2["previous_approved_minutes"] == 15


# ---------------------------------------------------------------------------
# 5. Mode 2: Pre-dispatch budgeted Task extension (§2.2)
# ---------------------------------------------------------------------------

def test_pre_dispatch_extension_updates_front_matter_preserving_markdown_prose_byte_for_byte(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pre-dispatch extension increments ``estimated_minutes.total`` and leaves prose byte-identical."""
    root, state, prose = _make_pre_dispatch_project(tmp_path, with_budget=True)
    # Even with require_human_approval=True, pre-dispatch skips review_proposal.
    _set_require_budget_approval(root, True)
    review_calls = []
    monkeypatch.setattr(
        budget_extension,
        "review_proposal",
        lambda *a, **k: review_calls.append(a) or {"decision": "accept"},
    )

    args = {
        "task_id":            "15",
        "additional_minutes": 30,
        "reason":             "Observed larger dataset shard count during prep; needs 30 extra minutes.",
    }
    assert preview_budget_extension_proposal(args, root) is None

    result = extend_task_budget(args, cwd=root)
    assert review_calls == []
    assert result["task_id"] == "15"
    assert result["mode"] == "pre_dispatch"
    assert result["initial_minutes"] == 60
    assert result["previous_approved_minutes"] == 0
    assert result["added_minutes"] == 30
    assert result["total_budget_minutes"] == 90
    assert result["elapsed_minutes"] == 0.0
    assert result["extension_count"] == 1
    assert result["stopped_cleared"] is False
    assert result["resumed_aliases"] == []

    graph = read_graph(state, details=["15"])
    node  = graph["details"]["15"]
    body  = node["body"]
    split = split_execution_budget_front_matter(body)
    assert split is not None
    assert split[2] == prose  # Byte-for-byte identical prose!

    parsed = read_execution_budget(body)
    assert parsed is not None
    assert parsed.definition["execution_budget"]["estimated_minutes"]["total"] == 90
    assert parsed.revision_reason == args["reason"]

    def_path = state / "tasks" / "15-gpu-eval" / node["current_definition"]
    assert stat.S_IMODE(def_path.stat().st_mode) == 0o444

    events   = read_worldline(state, root)
    recorded = next(e for e in events if e["event_id"] == result["event_id"])
    assert recorded["event"] == "task-budget-extended"
    assert recorded["mode"] == "pre_dispatch"


def test_pre_dispatch_task_without_execution_budget_raises_value_error(tmp_path: Path) -> None:
    """Extending a pre-dispatch Task lacking ``execution_budget`` front matter raises ``ValueError``."""
    root, _, _ = _make_pre_dispatch_project(tmp_path, with_budget=False)
    with pytest.raises(ValueError, match="Task 15 has no execution_budget to extend"):
        extend_task_budget(
            {
                "task_id":            "15",
                "additional_minutes": 15,
                "reason":             "Observed remaining work during preparation phase.",
            },
            cwd=root,
        )


# ---------------------------------------------------------------------------
# 6. Starter AGENTS.md & entry SKILL.md guidance (§2.3)
# ---------------------------------------------------------------------------

def test_starter_agents_md_and_entry_skill_include_no_polling_and_inspect_before_extending(
    tmp_path: Path,
) -> None:
    """Both starter ``AGENTS.md`` and ``skills/graphtraj/SKILL.md`` document the two guardrails."""
    root = tmp_path / "proj"
    agents_md = render_starter_agents_md(
        root, root / ".graphtraj" / "docs", root / ".graphtraj" / ".agent-worktrees" / "dev",
    )
    skill_md = (
        Path(__file__).resolve().parents[1] / "skills" / "graphtraj" / "SKILL.md"
    ).read_text(encoding="utf-8")

    for text in (agents_md, skill_md):
        assert "polling timer" in text.lower()
        assert "task_extend_budget" in text
        assert "additional_minutes" in text
        assert "session_reports" in text
        assert "session_read" in text
