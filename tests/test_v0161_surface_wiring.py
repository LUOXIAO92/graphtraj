"""Behavior tests for v0.16.1 MCP/CLI surface wiring, review text, --json and export_file."""

from __future__ import annotations

import io
import json
import re
import time
import unicodedata
from pathlib import Path
from typing import Any

import pytest
import yaml
from click.testing import CliRunner

from graphtraj.configuration.project_configuration import runner_directory
from graphtraj.execution.budget_extension import budget_extension_input_errors
from graphtraj.execution.runner_status import runtime_caller
from graphtraj.interfaces import gateway, mcp, tools
from graphtraj.interfaces.cli import graphtraj
from graphtraj.runtimes.antigravity.review import prepare_preapproval
from test_github_backup import _FAKE_GH
from test_task_graph import _artifacts, _configure, _write


def _execute(feature: str, arguments: dict[str, Any]) -> Any:
    """Execute one public operation through the shared gateway."""
    return gateway.handle_request({
        "action":    "execute",
        "feature":   feature,
        "arguments": arguments,
    })


def _budgeted_body(prose: str, total: int = 60, role: str = "engineer") -> str:
    """Build one valid execution_budget Markdown body."""
    return (
        "---\n"
        "difficulty: medium\n"
        "difficulty_reason: Surface wiring test fixture.\n"
        "execution_budget:\n"
        "  estimated_minutes:\n"
        f"    total: {total}\n"
        "  planned_sessions:\n"
        f"    {role}: 1\n"
        "  correction_rounds: 2\n"
        "  estimation_note: Surface test.\n"
        "  on_exceed: Report progress before extending.\n"
        "---\n"
        f"{prose}\n"
    )


def _task_def(
    task_id: str,
    task_name: str,
    *,
    parent_id: str | None = None,
    dependencies: list[str] | None = None,
    body: str = "Deliver this task.\n",
) -> dict[str, Any]:
    """Build one schema-v2 Task definition."""
    deps = list(dependencies or [])
    return {
        "schema_version":       2,
        "task_id":              task_id,
        "task_name":            task_name,
        "source":               f"local:{task_id}",
        "title":                f"Task {task_id}",
        "body":                 body,
        "dependencies":         deps,
        "dependency_artifacts": _artifacts(deps),
        "parent_id":            parent_id,
        "disposition":          "active",
        "replaced_by":          [],
        "retirement_reason":    None,
    }


def _columns(line: str) -> int:
    """Return a line's terminal display width, counting wide characters twice."""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in line)


def test_task_extend_budget_mcp_registration_and_cli_surface(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MCP task_extend_budget and CLI task extend-budget share schema, checks, and JSON output."""
    tool = tools.TOOLS["task_extend_budget"]
    assert tool.check is budget_extension_input_errors
    assert set(tool.input_schema["required"]) == {"task_id", "additional_minutes", "reason"}
    assert "export_file" in tools.TOOLS["task_graph"].input_schema["properties"]

    project = tmp_path / "proj"
    project.mkdir()
    _configure(project)
    monkeypatch.chdir(project)
    monkeypatch.setattr(mcp.CodexMainRecovery, "from_request", staticmethod(lambda _meta: None))

    prose = "Keep every character intact: 日本語 / 中文 / `code`.\n"
    reg = _execute("task_register", {
        "tasks": [
            _task_def("1", "stage-summary"),
            _task_def("2", "live-leaf", parent_id="1", body=_budgeted_body("Run benchmark.", 60)),
            _task_def("3", "pre-leaf", parent_id="1", dependencies=["2"], body=_budgeted_body(prose.rstrip("\n"), 60)),
        ],
    })
    assert not reg.failed, reg.document

    # Placeholder reason fails stateless validation in gateway before mutating anything.
    bad = _execute("task_extend_budget", {
        "task_id":            "3",
        "additional_minutes": 15,
        "reason":             "timeout",
    })
    assert bad.failed
    assert bad.document["error"]["code"] == "invalid-input"

    # CLI pre-dispatch extension with --json preserves Markdown prose byte-for-byte.
    runner = CliRunner()
    cli_pre = runner.invoke(
        graphtraj.main,
        [
            "task", "extend-budget",
            "--task-id", "3",
            "--additional-minutes", "15",
            "--reason", "Observed remaining edge-case matrix; adding 15 minutes.",
            "--json",
        ],
    )
    assert cli_pre.exit_code == 0, cli_pre.output
    pre_doc = json.loads(cli_pre.stdout)
    assert pre_doc["mode"] == "pre_dispatch"
    assert pre_doc["added_minutes"] == 15
    assert pre_doc["total_budget_minutes"] == 75
    assert pre_doc["extension_count"] == 1

    # Seed live execution-budget.yml on Task 2 and extend via MCP + CLI --resume --json.
    budget_file = project / ".graphtraj/state/tasks/2-live-leaf/execution-budget.yml"
    budget_file.write_text(
        yaml.safe_dump({
            "task_id": "2",
            "budget": {
                "difficulty": "medium",
                "difficulty_reason": "Live test.",
                "execution_budget": {
                    "estimated_minutes": {"total": 60},
                    "planned_sessions":  {"engineer": 1},
                    "correction_rounds": 2,
                    "estimation_note":   "Live test.",
                    "on_exceed":         "Inspect progress.",
                },
            },
            "started_at":        time.time() - 3000,
            "approved_minutes":  0,
            "allowance_minutes": 12.0,
            "stopped":           True,
            "notifications":     [{"kind": "planned_end"}],
            "stopping_checks":   [],
            "sessions":          {},
        }, sort_keys=False),
        encoding="utf-8",
    )

    mcp_live = _execute("task_extend_budget", {
        "task_id":            "2",
        "additional_minutes": 30,
        "reason":             "Confirmed epoch 8/12 in session_read; extending 30 min.",
        "resume":             True,
    })
    assert not mcp_live.failed, mcp_live.document
    assert mcp_live.document["mode"] == "live"
    assert mcp_live.document["total_budget_minutes"] == 90
    assert mcp_live.document["stopped_cleared"] is True

    # Bound child agent is refused with authority-denied.
    with runtime_caller(runner_directory(project), "2-live_leaf-handover0-engineer@engineer"):
        with pytest.raises(Exception) as exc_info:
            _execute("task_extend_budget", {
                "task_id":            "2",
                "additional_minutes": 10,
                "reason":             "Child attempting self-extension without authority.",
            })
    assert getattr(exc_info.value, "code", None) == "authority-denied"


@pytest.mark.parametrize(
    "locale, chinese",
    [
        ({"LANG": "zh_CN.UTF-8"}, True),
        ({"LANG": "en_US.UTF-8"}, False),
    ],
)
def test_task_extend_budget_review_message_and_antigravity_preapproval(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    locale: dict[str, str],
    chinese: bool,
) -> None:
    """Opt-in require_human_approval uses dedicated task_extend_budget review wording."""
    for name in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(name, raising=False)
    for name, value in locale.items():
        monkeypatch.setenv(name, value)

    proposal = {
        "request": {
            "task_id":            "15",
            "additional_minutes": 25,
            "reason":             "Observed steady solver convergence; 25 min remaining.",
            "resume":             True,
        },
        "before":    {"task_id": "15", "initial_minutes": 60, "approved_minutes": 0, "stopped": True},
        "after":     {"task_id": "15", "initial_minutes": 60, "approved_minutes": 25, "stopped": False},
        "authority": [],
    }
    heading, message = mcp.format_review_message(proposal, "task_extend_budget")
    lines = message.split("\n")
    assert heading == lines[0]
    assert "Task 15" in lines[0]
    assert "25" in re.findall(r"\d+", lines[1])
    assert "Accept" in lines[2] and "Decline" in lines[2]
    assert all(_columns(line) <= 100 for line in lines[:3])
    assert bool(re.search(r"[\u4e00-\u9fff]", "\n".join(lines[:3]))) is chinese
    assert any("Task 15" in line for line in lines[3:])

    # Verify Antigravity PreToolUse preapproval returns None by default and force_ask when opted in.
    project = tmp_path / "ag-proj"
    project.mkdir()
    _configure(project)
    monkeypatch.chdir(project)
    monkeypatch.setattr(mcp.CodexMainRecovery, "from_request", staticmethod(lambda _meta: None))
    _execute("task_register", _task_def("15", "optin-leaf", body=_budgeted_body("Run solver.", 60)))
    budget_file = project / ".graphtraj/state/tasks/15-optin-leaf/execution-budget.yml"
    budget_file.write_text(
        yaml.safe_dump({
            "task_id": "15",
            "budget": {
                "difficulty": "medium",
                "difficulty_reason": "Opt-in review test.",
                "execution_budget": {
                    "estimated_minutes": {"total": 60},
                    "planned_sessions":  {"engineer": 1},
                    "correction_rounds": 2,
                    "estimation_note":   "Opt-in test.",
                    "on_exceed":         "Inspect progress.",
                },
            },
            "started_at":        time.time() - 3000,
            "approved_minutes":  0,
            "allowance_minutes": 10.0,
            "stopped":           False,
            "notifications":     [],
            "stopping_checks":   [],
            "sessions":          {},
        }, sort_keys=False),
        encoding="utf-8",
    )

    request = {
        "action":    "execute",
        "feature":   "task_extend_budget",
        "arguments": {
            "task_id":            "15",
            "additional_minutes": 25,
            "reason":             "Observed steady solver convergence; 25 min remaining.",
        },
    }
    assert prepare_preapproval(project, project, "conv-1", "tasks", request) is None

    config_path = project / ".graphtraj/config.yml"
    cfg_doc = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    cfg_doc["execution_budget"] = {"require_human_approval": True}
    config_path.write_text(yaml.safe_dump(cfg_doc, sort_keys=False), encoding="utf-8")

    pre = prepare_preapproval(project, project, "conv-1", "tasks", request)
    assert pre is not None
    assert "Task 15" in pre["reason"].splitlines()[0]
    assert "25" in pre["reason"].splitlines()[1]


def test_codex_mcp_serve_binds_elicitation_for_opt_in_task_extend_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Direct Codex MCP serve binds recovery_review for task_extend_budget when opted in."""
    project = tmp_path / "codex-proj"
    project.mkdir()
    _configure(project)
    config_path = project / ".graphtraj/config.yml"
    cfg_doc = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    cfg_doc["execution_budget"] = {"require_human_approval": True}
    config_path.write_text(yaml.safe_dump(cfg_doc, sort_keys=False), encoding="utf-8")
    monkeypatch.chdir(project)
    monkeypatch.setattr(mcp.CodexMainRecovery, "from_request", staticmethod(lambda _meta: None))

    _execute("task_register", _task_def("15", "codex-leaf", body=_budgeted_body("Run job.", 60)))
    budget_file = project / ".graphtraj/state/tasks/15-codex-leaf/execution-budget.yml"
    budget_file.write_text(
        yaml.safe_dump({
            "task_id": "15",
            "budget": {
                "difficulty": "medium",
                "difficulty_reason": "Codex review test.",
                "execution_budget": {
                    "estimated_minutes": {"total": 60},
                    "planned_sessions":  {"engineer": 1},
                    "correction_rounds": 2,
                    "estimation_note":   "Codex test.",
                    "on_exceed":         "Inspect progress.",
                },
            },
            "started_at":        time.time() - 3000,
            "approved_minutes":  0,
            "allowance_minutes": 10.0,
            "stopped":           False,
            "notifications":     [],
            "stopping_checks":   [],
            "sessions":          {},
        }, sort_keys=False),
        encoding="utf-8",
    )

    output = io.StringIO()
    sent: list[dict[str, Any]] = []

    class InteractiveClient(io.StringIO):
        def __init__(self) -> None:
            super().__init__()
            self._queue = [
                json.dumps({
                    "jsonrpc": "2.0",
                    "id":      1,
                    "method":  "initialize",
                    "params":  {"capabilities": {"elicitation": {"form": {}}}},
                }) + "\n",
                json.dumps({
                    "jsonrpc": "2.0",
                    "id":      2,
                    "method":  "tools/call",
                    "params":  {
                        "name": "tasks",
                        "arguments": {
                            "action":    "execute",
                            "feature":   "task_extend_budget",
                            "arguments": {
                                "task_id":            "15",
                                "additional_minutes": 20,
                                "reason":             "Observed steady progress; 20 minutes remaining.",
                            },
                        },
                        "_meta": {"threadId": "thread-1"},
                    },
                }) + "\n",
            ]

        def readline(self, size: int = -1) -> str:
            if self._queue:
                return self._queue.pop(0)
            lines = [json.loads(line) for line in output.getvalue().splitlines() if line.strip()]
            elicit = next((msg for msg in lines if msg.get("method") == "elicitation/create"), None)
            if elicit is not None and not sent:
                sent.append(elicit)
                return json.dumps({
                    "jsonrpc": "2.0",
                    "id":      elicit["id"],
                    "result":  {
                        "action":  "accept",
                        "content": {},
                        "_meta":   {"approvals_reviewer": "auto_review"},
                    },
                }) + "\n"
            return ""

    with runtime_caller(runner_directory(project), None):
        mcp.serve(InteractiveClient(), output)
    messages = [json.loads(line) for line in output.getvalue().splitlines() if line.strip()]
    assert sent, messages
    assert "Task 15" in sent[0]["params"]["message"].splitlines()[0]
    call_reply = next(msg for msg in messages if msg.get("id") == 2)
    assert not call_reply["result"]["isError"]
    assert call_reply["result"]["structuredContent"]["total_budget_minutes"] == 80


def test_export_revision_partial_revise_json_cli_and_file_help(
    temporary_git_repository: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Export JSON -> edit -> revise, partial revise, --json across CLI commands, and --*-file help."""
    import sys

    fake_gh = tmp_path / "bin" / "gh"
    fake_gh.parent.mkdir(exist_ok=True)
    fake_gh.write_text(f"#!{sys.executable}\n{_FAKE_GH}", encoding="utf-8")
    fake_gh.chmod(0o755)
    gh_state = tmp_path / "gh-state.json"
    gh_state.write_text(json.dumps({"issues": [], "mode": "online", "requests": []}), encoding="utf-8")
    iso_home = tmp_path / "home"
    iso_home.mkdir(exist_ok=True)
    monkeypatch.setenv("HOME", str(iso_home))
    monkeypatch.setenv("FAKE_GH_STATE", str(gh_state))
    monkeypatch.setenv("PATH", f"{fake_gh.parent}:/usr/bin:/bin")

    project = temporary_git_repository
    cfg = project / ".graphtraj/config.yml"
    cfg.parent.mkdir(exist_ok=True)
    cfg.write_text(
        yaml.safe_dump({
            "version": 1,
            "paths": {
                "project_root":    ".",
                "docs":            "docs",
                "agent_worktrees": ".graphtraj/worktrees",
                "state":           ".graphtraj/state",
            },
            "agent_runner": {"dispatch_depth": 1, "max_concurrency": 2},
            "backup":       {"repository": "owner/repo", "host": "github.com", "overview_issue": True},
        }, sort_keys=False),
        encoding="utf-8",
    )
    (project / ".graphtraj/roles.yml").write_text(
        yaml.safe_dump({
            "roles":     {"engineer": {"runtime": "codex", "model": "model-a", "worktree_access": "write"}},
            "role_tree": {"engineer": {}},
        }, sort_keys=False),
        encoding="utf-8",
    )
    monkeypatch.chdir(project)
    monkeypatch.setattr(mcp.CodexMainRecovery, "from_request", staticmethod(lambda _meta: None))
    runner = CliRunner()

    reg = _execute("task_register", {
        "tasks": [
            _task_def("1", "summary"),
            _task_def("2", "leaf-a", parent_id="1", body=_budgeted_body("Original alpha text.", 60)),
            _task_def("3", "leaf-b", parent_id="1", dependencies=["2"], body=_budgeted_body("Original beta text.", 45)),
        ],
    })
    assert not reg.failed, reg.document

    # CLI task graph --export-revision --json -> local replace -> CLI task revise --json.
    exp = runner.invoke(
        graphtraj.main,
        ["task", "graph", "--details", "2", "--export-revision", "tmp/rev-2.json", "--json"],
    )
    assert exp.exit_code == 0, exp.output
    exp_doc = json.loads(exp.stdout)
    exported_path = project / "tmp/rev-2.json"
    assert exp_doc["exported_file"] == str(exported_path.resolve())
    exported_path.write_text(
        exported_path.read_text(encoding="utf-8").replace("Original alpha text.", "Updated alpha text."),
        encoding="utf-8",
    )
    rev = runner.invoke(
        graphtraj.main,
        ["task", "revise", "--revision-file", str(exported_path), "--json"],
    )
    assert rev.exit_code == 0, rev.output
    assert json.loads(rev.stdout)["event"] == "task-graph-revised"

    # MCP task_graph export_file works identically.
    mcp_exp = _execute("task_graph", {"details": ["3"], "export_file": "tmp/mcp-rev-3.json"})
    assert not mcp_exp.failed, mcp_exp.document
    assert (project / "tmp/mcp-rev-3.json").is_file()

    # CLI --json across members, update, complete, backup, runtimes, roles organize, worldline read.
    ev_file = project / "tmp/ev.md"
    ev_file.write_text("Verified evidence.\n", encoding="utf-8")
    upd_file = project / "tmp/update.json"
    upd_file.write_text(json.dumps({
        "task_id": "2", "status": "ready", "active_team_ordinal": None,
        "worktree": None, "branch": None, "current_candidate": None,
        "caused_by_event_ids": [], "evidence_refs": ["tmp/ev.md"],
    }), encoding="utf-8")
    upd = runner.invoke(graphtraj.main, ["task", "update", "--state-file", str(upd_file), "--json"])
    assert upd.exit_code == 0, upd.output
    assert json.loads(upd.stdout)["to_status"] == "ready"

    cur_def_2 = json.loads(
        runner.invoke(graphtraj.main, ["task", "graph", "--view", "full", "--details", "2", "--json"]).stdout
    )["details"]["2"]["current_definition"]
    cmp_file = project / "tmp/complete.json"
    cmp_file.write_text(json.dumps({
        "task_id": "2", "current_definition": cur_def_2, "reason": "Done.",
        "caused_by_event_ids": [], "evidence_refs": ["tmp/ev.md"], "cancelled_scope": {},
    }), encoding="utf-8")
    cmp_res = runner.invoke(graphtraj.main, ["task", "complete", "--completion-file", str(cmp_file), "--json"])
    assert cmp_res.exit_code == 0, cmp_res.output
    assert json.loads(cmp_res.stdout)["task_id"] == "2"

    for argv, key in (
        (["task", "members", "--json"], "members"),
        (["task", "backup", "--task-id", "2", "--no-overview", "--json"], "outcome"),
        (["runtimes", "--json"], "runtimes"),
        (["roles", "organize", "--json"], "roles"),
        (["worldline", "read", "--json"], "events"),
    ):
        res = runner.invoke(graphtraj.main, argv)
        assert res.exit_code == 0, f"{argv}: {res.output}"
        parsed = json.loads(res.stdout)
        assert key in parsed, (argv, parsed)

    # Default worldline read (without --json) keeps JSONL output.
    wl_jsonl = runner.invoke(graphtraj.main, ["worldline", "read"])
    assert wl_jsonl.exit_code == 0, wl_jsonl.output
    assert all(isinstance(json.loads(line), dict) for line in wl_jsonl.stdout.splitlines() if line.strip())

    # All --*-file options clarify both .json and .yml/.yaml support in --help.
    for argv in (
        ["task", "register", "--help"],
        ["task", "revise", "--help"],
        ["task", "complete", "--help"],
        ["task", "update", "--help"],
        ["delivery-state", "apply", "--help"],
        ["roles", "organize", "--help"],
        ["connections", "--help"],
        ["worldline", "append", "--help"],
    ):
        help_res = runner.invoke(graphtraj.main, argv)
        assert help_res.exit_code == 0, help_res.output
        assert ".json" in help_res.stdout and ".yml" in help_res.stdout, (argv, help_res.stdout)
