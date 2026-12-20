"""Three-scale multi-scale GitHub Issues DAG rendering, batch sync and cascade refresh."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from graphtraj.graph.github_backup import (
    MAX_MACRO_NODES,
    _issue_refs,
    _progress,
    _render,
    _render_overview,
    backup_task,
    backup_tasks,
    resolve_backup_target,
)
from graphtraj.interfaces import gateway
from test_github_backup import _DELETED, _FAKE_GH, _answer, _issue, _issues, _parents
from test_task_graph import _artifacts


@pytest.fixture
def remote(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Install the fake ``gh`` starting with 10 unrelated Issues in owner/repo."""
    executable = tmp_path / "bin" / "gh"
    executable.parent.mkdir()
    executable.write_text("#!{0}\n{1}".format(sys.executable, _FAKE_GH), encoding="utf-8")
    executable.chmod(0o755)
    issues = [
        {
            "number":   number,
            "id":       number,
            "node_id":  "X_%d" % number,
            "html_url": "https://github.com/owner/repo/issues/%d" % number,
            "title":    "External issue %d" % number,
            "body":     "Reported externally.",
            "state":    "open",
        }
        for number in range(1, 11)
    ]
    path = tmp_path / "remote.json"
    path.write_text(json.dumps({"issues": issues, "mode": "online", "requests": []}), encoding="utf-8")
    monkeypatch.setenv("FAKE_GH_STATE", str(path))
    monkeypatch.setenv("PATH", "{0}:{1}".format(executable.parent, "/usr/bin:/bin"))
    return path


@pytest.fixture
def project(temporary_git_repository: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Configure a clean project with no Tasks registered yet."""
    project = temporary_git_repository
    config  = project / ".graphtraj" / "config.yml"
    config.parent.mkdir()
    config.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "paths": {
                    "project_root":    ".",
                    "docs":            "docs",
                    "agent_worktrees": ".graphtraj/worktrees",
                    "state":           ".graphtraj/state",
                },
                "agent_runner": {"max_concurrency": 2},
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.chdir(project)
    return project


def _task(task_id: str, **facts: Any) -> dict[str, Any]:
    """Build a valid schema_version 2 Task definition."""
    definition = {
        "task_id":           task_id,
        "task_name":         "task-{0}".format(task_id),
        "source":            "local:{0}".format(task_id),
        "title":             "Task {0}".format(task_id),
        "body":              "Deliver task {0}.\n".format(task_id),
        "dependencies":      [],
        "schema_version":    2,
        "parent_id":         None,
        "disposition":       "active",
        "replaced_by":       [],
        "retirement_reason": None,
        **facts,
    }
    if "dependency_artifacts" not in definition:
        definition["dependency_artifacts"] = _artifacts(definition["dependencies"])
    return definition


def _operate(feature: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Execute one public local operation and require success."""
    result = gateway.handle_request({"action": "execute", "feature": feature, "arguments": arguments})
    assert not result.failed, result.document
    return result.document


def _record(
    task_id: str,
    *,
    title: str | None = None,
    status: str = "pending",
    disposition: str = "active",
    parent_id: str | None = None,
    children: list[str] | None = None,
    dependencies: list[str] | None = None,
    dependency_artifacts: dict[str, str] | None = None,
    replaced_by: list[str] | None = None,
) -> dict[str, Any]:
    """Build one synthetic Task Graph record for pure rendering checks."""
    return {
        "task_id":              task_id,
        "task_name":            "task-{0}".format(task_id),
        "title":                title or "Task {0}".format(task_id),
        "status":               status,
        "disposition":          disposition,
        "active":               disposition == "active",
        "parent_id":            parent_id,
        "children":             list(children or []),
        "dependencies":         list(dependencies or []),
        "dependency_artifacts": dict(dependency_artifacts or {}),
        "replaced_by":          list(replaced_by or []),
    }


def _requests(remote: Path) -> list[dict[str, Any]]:
    """Return every logged fake ``gh`` request."""
    return json.loads(remote.read_text(encoding="utf-8"))["requests"]


def _edit_remote_issue(remote: Path, repository: str, number: int, **updates: Any) -> None:
    """Simulate a manual remote edit on one Issue."""
    document = json.loads(remote.read_text(encoding="utf-8"))
    target   = next(
        issue for issue in document["issues"]
        if (issue.get("repository", "owner/repo"), issue["number"]) == (repository, number)
    )
    target.update(updates)
    remote.write_text(json.dumps(document), encoding="utf-8")


def test_issue_refs_resolves_same_repo_cross_repo_and_ignores_overview_and_ambiguity() -> None:
    """Same-repo maps to #N, unique cross-repo to owner/repo#N; overview & ambiguous are ignored."""
    records = {tid: _record(tid) for tid in ("1", "2", "3", "4", "5")}
    backups = [
        {"task_id": "__overview__", "host": "github.com", "repository": "owner/repo",
         "issue": {"number": 99}},
        {"task_id": "1", "host": "github.com", "repository": "owner/repo",
         "issue": {"number": 11}},
        {"task_id": "2", "host": "github.com", "repository": "owner/other",
         "issue": {"number": 22}},
        # Task 3 is ambiguously mapped to two other repositories on the same host.
        {"task_id": "3", "host": "github.com", "repository": "owner/other",
         "issue": {"number": 31}},
        {"task_id": "3", "host": "github.com", "repository": "owner/third",
         "issue": {"number": 32}},
        # Task 4 is mapped only on another host.
        {"task_id": "4", "host": "ghe.example.com", "repository": "owner/repo",
         "issue": {"number": 44}},
        # Task 5 is pending creation (issue is None).
        {"task_id": "5", "host": "github.com", "repository": "owner/repo",
         "issue": None},
    ]
    refs = _issue_refs(backups, "github.com", "owner/repo", {**records, "__overview__": {}})
    assert refs == {"1": "#11", "2": "owner/other#22"}


def test_clickable_refs_in_metadata_table_meso_summary_and_micro_1hop_subgraph() -> None:
    """Metadata rows, Meso Summary DAG with nested sub-Summary, and Leaf 1-hop subgraph render #N links."""
    records = {
        "1": _record("1", title="Root Stage", status="implementing", children=["2", "3"]),
        "2": _record("2", title="Sub Stage", status="implementing", parent_id="1", children=["4", "5"]),
        "3": _record(
            "3", title="Leaf Synth", status="pending", parent_id="1",
            dependencies=["2", "6", "7", "8"],
            dependency_artifacts={"2": "sub-stage output", "6": "unmapped draft"},
            replaced_by=["9", "10"],
        ),
        "4": _record("4", title="Sub A", status="integrated", parent_id="2"),
        "5": _record("5", title="Sub B", status="ready", parent_id="2", dependencies=["4"]),
        "6": _record("6", title="Unmapped Dep", status="integrated"),
        "7": _record("7", title="Bare Mapped Dep", status="integrated"),
        "8": _record("8", title="Cross Repo Dep", status="integrated"),
        "9": _record("9", title="Same Repo Replacement", status="pending"),
        "10": _record("10", title="Unmapped Replacement", status="pending"),
        "11": _record("11", title="Downstream Consumer", status="pending",
                      dependencies=["3"], dependency_artifacts={"3": "leaf report"}),
        "12": _record("12", title="Two Hop Distant", status="pending", dependencies=["11"]),
        "13": _record("13", title="Replaced Predecessor", status="pending",
                      disposition="superseded", replaced_by=["3"]),
    }
    refs = {
        "1": "#101", "2": "#102", "3": "#103", "7": "#107",
        "8": "owner/other#8", "9": "#109", "11": "owner/other#11", "13": "#113",
    }

    # Meso Scale (Summary Task 1 with nested sub-Summary 2).
    summary_task = {**_task("1", title="Root Stage"), "status": "implementing", "active": True}
    summary_body = _render(summary_task, "m1", records, issue_refs=refs)["body"]
    assert "## Local Summary DAG" in summary_body
    assert "Integrated required children: 0 / 2" in summary_body
    assert '  T2["🔄 2 (#102) Sub Stage<br/>implementing · 1/2 sub-tasks"]' in summary_body
    assert '  T3["⏳ 3 (#103) Leaf Synth<br/>pending"]' in summary_body
    assert '  T8["✅ 8 Cross Repo Dep<br/>integrated<br/>owner/other#8"]' in summary_body
    assert "| `2` | #102 | 🔄 `implementing` | Sub Stage |" in summary_body
    assert "| `3` | #103 | ⏳ `pending` | Leaf Synth |" in summary_body
    assert "Local Dependency Subgraph (1-hop)" not in summary_body

    # Micro Scale (Leaf Task 3 with metadata links and 1-hop collapsed subgraph).
    leaf_task = {
        **_task(
            "3", title="Leaf Synth", parent_id="1",
            dependencies=["2", "6", "7", "8"],
            dependency_artifacts={"2": "sub-stage output", "6": "unmapped draft"},
            replaced_by=["9", "10"],
        ),
        "status": "pending",
        "active": True,
    }
    leaf_body = _render(leaf_task, "m3", records, issue_refs=refs)["body"]
    assert "| Parent | `1` (#101) |" in leaf_body
    assert (
        "| Dependencies | `2` (#102 · sub-stage output), `6` (unmapped draft), "
        "`7` (#107), `8` (owner/other#8) |"
    ) in leaf_body
    assert "| Replaced by | `9` (#109), `10` |" in leaf_body
    assert "<details>\n<summary>Local Dependency Subgraph (1-hop)</summary>" in leaf_body
    assert "<details open" not in leaf_body
    assert '  T3["⏳ 3 (#103) Leaf Synth<br/>pending"]' in leaf_body
    assert '  T11["⏳ 11 Downstream Consumer<br/>pending<br/>owner/other#11"]' in leaf_body
    assert '  T2 -->|"sub-stage output"| T3' in leaf_body
    assert '  T13 -->|"replaced by"| T3' in leaf_body
    assert '  T3 -->|"leaf report"| T11' in leaf_body
    assert '  T3 -->|"replaced by"| T9' in leaf_body
    assert "  style T3 stroke-width:3px" in leaf_body
    # 2-hop Task 12 must not appear in the 1-hop subgraph.
    assert "T12" not in leaf_body

    # Legacy 2-arg _progress call continues to work cleanly on minimal dicts.
    minimal = {
        "1": {"title": "One", "status": "integrated", "disposition": "active",
              "dependencies": [], "dependency_artifacts": {}},
    }
    assert "Integrated required children: 1 / 1" in _progress(minimal, ["1"])


def test_macro_overview_folds_history_beyond_25_units_and_deduplicates_projected_edges() -> None:
    """Over 25 top-level units fold older history into H while keeping unfinished + prerequisites."""
    records: dict[str, dict[str, Any]] = {}
    # Exempt standing task 100 must be excluded from top-level macro units and edges.
    records["100"] = _record("100", title="Standing Exempt", status="ready")

    for idx in range(1, 31):
        tid = str(idx)
        deps: list[str] = []
        artifacts: dict[str, str] = {}
        if idx > 1:
            deps = [str(idx - 1)]
            artifacts = {str(idx - 1): "stage {0} output".format(idx - 1)}
        status = "integrated" if idx <= 28 else "implementing"
        records[tid] = _record(tid, title="Stage {0}".format(idx), status=status,
                               dependencies=deps, dependency_artifacts=artifacts)

    # Make unfinished unit 30 also directly depend on old unit 2 (which depends on folded unit 1),
    # and add a nested child under unit 29 that adds a second distinct artifact from unit 28.
    records["30"]["dependencies"].append("2")
    records["30"]["dependency_artifacts"]["2"] = "early architecture baseline"
    records["29"]["children"] = ["291", "292"]
    records["291"] = _record(
        "291", title="Child A", status="integrated", parent_id="29",
        dependencies=["28"],
        dependency_artifacts={"28": "very long deliverable description that exceeds seventy two characters in total length for truncation"},
    )
    records["292"] = _record(
        "292", title="Child B", status="pending", parent_id="29",
        dependencies=["291", "100"], dependency_artifacts={"291": "internal edge", "100": "exempt edge"},
    )

    refs = {"2": "#202", "29": "#229", "30": "owner/other#30"}
    rendered = _render_overview(records, "ov123", refs, exempt_tasks=frozenset({"100"}))
    body     = rendered["body"]

    assert rendered["title"] == "[GraphTraj] Project Task Graph Overview"
    assert rendered["state"] == "open"
    assert body.startswith("<!-- graphtraj-project-overview marker=ov123 -->\n")
    assert "| Milestones / Top-level Stages | 30 |" in body
    assert "## Macro Task Graph" in body
    assert "## Stage & Top-Level Index" in body
    assert "T100" not in body

    # Visible top-level units: 29, 30 (unfinished) + 2, 28 (immediate prerequisites) + 21 most recent (7..27) = 25.
    # Folded units: 1, 3, 4, 5, 6 (5 integrated units).
    assert '  H["📦 Earlier History<br/>5 top-level stages/tasks (5 integrated)"]' in body
    assert "  H --> T2" in body
    assert "  H --> T7" in body
    assert body.count("  H --> T2") == 1
    assert '  T2["✅ 2 (#202) Stage 2<br/>integrated"]' in body
    assert '  T29["🔄 29 (#229) Stage 29<br/>implementing · 1/2 children"]' in body
    assert '  T30["🔄 30 Stage 30<br/>implementing<br/>owner/other#30"]' in body
    # Folded unit 1 must not appear as an individual node or index row.
    assert '  T1["' not in body
    assert "| `1` |" not in body
    assert "| `29` | #229 | Summary (1/2) | 🔄 `implementing` | Stage 29 |" in body
    assert "| `30` | owner/other#30 | Task | 🔄 `implementing` | Stage 30 |" in body

    # Multiple distinct artifacts between unit 28 and unit 29 are aggregated into one edge with (+1 more).
    edges_28_29 = [line for line in body.splitlines() if line.startswith("  T28 -->") and line.endswith(" T29")]
    assert len(edges_28_29) == 1
    assert "(+1 more)" in edges_28_29[0]
    # Internal edge 291 -> 292 inside Summary 29 must not produce a self-edge T29 --> T29.
    assert "T29 -->" not in "\n".join(
        line for line in body.splitlines() if line.strip().startswith("T29 -->") and line.strip().endswith("T29")
    )

    # When unfinished + prerequisites exceed MAX_MACRO_NODES, keep all of them and fold older finished ones.
    many_unfinished = {
        str(idx): _record(
            str(idx),
            status="integrated" if idx <= 3 else "pending",
            dependencies=[str(idx - 1)] if idx > 1 else [],
        )
        for idx in range(1, MAX_MACRO_NODES + 6)
    }
    big_body = _render_overview(many_unfinished, "ov2")["body"]
    # Units 4..30 are 27 unfinished, unit 3 is immediate prerequisite of 4; units 1 and 2 fold into H.
    assert '  H["📦 Earlier History<br/>2 top-level stages/tasks (2 integrated)"]' in big_body
    assert "  H --> T3" in big_body
    assert '  T4["' in big_body and '  T30["' in big_body


def test_resolve_backup_target_reads_config_and_validates_overrides(project: Path) -> None:
    """resolve_backup_target supports raw config.yml backup section before ProjectConfiguration adds it."""
    # Without backup: section, explicit repository is required.
    with pytest.raises(ValueError, match="repository"):
        resolve_backup_target(project)
    assert resolve_backup_target(project, repository="owner/repo") == ("owner/repo", "github.com", True)

    config_path = project / ".graphtraj" / "config.yml"
    document    = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    document["backup"] = {
        "repository":     "owner/configured",
        "host":           "ghe.example.com",
        "overview_issue": False,
    }
    config_path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")

    assert resolve_backup_target(project) == ("owner/configured", "ghe.example.com", False)
    assert resolve_backup_target(project, repository="owner/override") == (
        "owner/override", "ghe.example.com", False,
    )
    assert resolve_backup_target(project, host="github.com") == ("owner/configured", "github.com", False)

    # Invalid backup configuration keys or types are rejected.
    document["backup"]["unknown_key"] = True
    config_path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    with pytest.raises(ValueError, match="backup"):
        resolve_backup_target(project)

    document["backup"] = {"repository": "owner/configured", "overview_issue": "yes"}
    config_path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    with pytest.raises(ValueError, match="overview_issue"):
        resolve_backup_target(project)


def test_backup_tasks_two_pass_sync_idempotence_and_dual_repo_isolation(
    project: Path, remote: Path,
) -> None:
    """Two-pass batch sync links #N bidirectionally, reruns unchanged, and isolates secondary-repo Tasks."""
    state = project / ".graphtraj" / "state"
    _operate("task_register", _task("10", title="Genesis Baseline"))
    _operate("task_register", _task("1", title="Stage One", dependencies=["10"]))
    _operate("task_register", _task("2", title="Alpha", parent_id="1", dependencies=["10"]))
    _operate("task_register", _task("3", title="Beta", parent_id="1", dependencies=["2"]))
    _operate("task_register", _task("4", title="Secondary Repo Task", dependencies=["10"]))

    # Map Task 4 exclusively to owner/other first (dual-repo setup).
    sec, sec_failed = backup_task(state, "4", "owner/other")
    assert not sec_failed and sec["outcome"] == "created"
    assert sec["backup"]["issue"]["number"] == 1
    assert "overview" not in sec  # Never auto-create overview in an unconfigured secondary repo.

    # Batch sync to owner/repo skips Task 4, creates 1/2/3/10 + __overview__, and resolves bidirectional #N.
    doc, failed = backup_tasks(state, "owner/repo")
    assert not failed and doc["outcome"] == "completed"
    assert doc["summary"] == {
        "created": 4, "recreated": 0, "updated": 0, "unchanged": 0, "conflict": 0, "failed": 0,
    }
    assert [item["task_id"] for item in doc["results"]] == ["1", "2", "3", "10"]
    assert doc["overview"]["outcome"] == "created"
    assert _parents(remote) == {"12": 11, "13": 11}

    # Task 1 (#11) was created before 2 (#12), 3 (#13) and 10 (#14), yet Pass 2 populated all #N links!
    summary_body = _issues(remote)[11]["body"]
    assert "| Dependencies | `10` (#14 · delivered module of Task 10) |" in summary_body
    assert '  T2["⏳ 2 (#12) Alpha<br/>pending"]' in summary_body
    assert '  T3["⏳ 3 (#13) Beta<br/>pending"]' in summary_body
    assert "| `2` | #12 | ⏳ `pending` | Alpha |" in summary_body
    assert "| `3` | #13 | ⏳ `pending` | Beta |" in summary_body

    # Task 2 (#12) has Parent #11 AND downstream neighbor #13 + upstream #14 in its 1-hop subgraph!
    alpha_body = _issues(remote)[12]["body"]
    assert "| Parent | `1` (#11) |" in alpha_body
    assert '  T2["⏳ 2 (#12) Alpha<br/>pending"]' in alpha_body
    assert '  T3["⏳ 3 (#13) Beta<br/>pending"]' in alpha_body
    assert '  T10["⏳ 10 (#14) Genesis Baseline<br/>pending"]' in alpha_body
    assert "  style T2 stroke-width:3px" in alpha_body

    # Overview Issue (#15) stays open and links both same-repo #11/#14 and cross-repo owner/other#1.
    overview_issue = _issues(remote)[15]
    assert overview_issue["title"] == "[GraphTraj] Project Task Graph Overview"
    assert overview_issue["state"] == "open"
    assert "<!-- graphtraj-project-overview marker=" in overview_issue["body"]
    assert '  T1["⏳ 1 (#11) Stage One<br/>pending · 0/2 children"]' in overview_issue["body"]
    assert '  T4["⏳ 4 Secondary Repo Task<br/>pending<br/>owner/other#1"]' in overview_issue["body"]
    assert "| `4` | owner/other#1 | Task | ⏳ `pending` | Secondary Repo Task |" in overview_issue["body"]

    # Idempotent re-run sends zero POST/PATCH/DELETE writes.
    writes_before = [req for req in _requests(remote) if req["method"] in ("POST", "PATCH", "DELETE")]
    again, failed_again = backup_tasks(state, "owner/repo")
    writes_after = [req for req in _requests(remote) if req["method"] in ("POST", "PATCH", "DELETE")]
    assert not failed_again and again["outcome"] == "completed"
    assert again["summary"] == {
        "created": 0, "recreated": 0, "updated": 0, "unchanged": 4, "conflict": 0, "failed": 0,
    }
    assert again["overview"]["outcome"] == "unchanged"
    assert writes_after == writes_before

    # Explicit task_ids CAN target a cross-repo task when requested intentionally.
    explicit, explicit_failed = backup_tasks(state, "owner/repo", task_ids=["4"], include_overview=False)
    assert not explicit_failed and explicit["summary"]["created"] == 1
    assert explicit["overview"] is None


def test_backup_tasks_preserves_conflict_protection_and_recreates_http_410(
    project: Path, remote: Path,
) -> None:
    """Batch sync reports remote conflicts without clobbering and recreates HTTP 410 deleted Issues."""
    state = project / ".graphtraj" / "state"
    _operate("task_register", _task("10", title="Base"))
    _operate("task_register", _task("1", title="Stage", dependencies=["10"]))
    _operate("task_register", _task("2", title="Child A", parent_id="1", dependencies=["10"]))
    _operate("task_register", _task("3", title="Child B", parent_id="1", dependencies=["2"]))

    initial, failed = backup_tasks(state, "owner/repo")
    assert not failed
    num    = {item["task_id"]: item["backup"]["issue"]["number"] for item in initial["results"]}
    ov_num = initial["overview"]["backup"]["issue"]["number"]

    # Hand-edit Task 2 remotely, delete Task 3 (HTTP 410), and delete the Overview Issue (HTTP 410).
    _edit_remote_issue(remote, "owner/repo", num["2"], title="Remote Manual Edit")
    _answer(remote, num["3"], _DELETED)
    _answer(remote, ov_num, _DELETED)

    partial, is_failed = backup_tasks(state, "owner/repo")
    assert is_failed and partial["outcome"] == "partial"
    assert partial["summary"] == {
        "created": 0, "recreated": 1, "updated": 1, "unchanged": 1, "conflict": 1, "failed": 0,
    }
    by_id = {item["task_id"]: item for item in partial["results"]}
    assert by_id["1"]["outcome"] == "updated"
    assert by_id["2"]["outcome"] == "conflict"
    assert _issues(remote)[num["2"]]["title"] == "Remote Manual Edit"

    new_3 = by_id["3"]["backup"]["issue"]["number"]
    assert by_id["3"]["outcome"] == "recreated"
    assert by_id["3"]["replaced_issue"]["number"] == num["3"]
    assert _parents(remote)[str(new_3)] == num["1"]

    # Earlier Task 1 AND recreated connected leaf Task 3 both carry the new #new_3 reference.
    assert "#{0}".format(new_3) in _issues(remote)[num["1"]]["body"]
    assert '  T3["⏳ 3 (#{0}) Child B<br/>pending"]'.format(new_3) in _issues(remote)[new_3]["body"]
    assert partial["overview"]["outcome"] == "recreated"
    assert partial["overview"]["replaced_issue"]["number"] == ov_num

    # Immediate repeat run on all non-conflicting tasks is idempotent with zero writes.
    writes_before = [req for req in _requests(remote) if req["method"] in ("POST", "PATCH", "DELETE")]
    repeat, repeat_failed = backup_tasks(state, "owner/repo", task_ids=["1", "3", "10"])
    writes_after = [req for req in _requests(remote) if req["method"] in ("POST", "PATCH", "DELETE")]
    assert not repeat_failed and repeat["outcome"] == "completed"
    assert repeat["summary"] == {
        "created": 0, "recreated": 0, "updated": 0, "unchanged": 3, "conflict": 0, "failed": 0,
    }
    assert repeat["overview"]["outcome"] == "unchanged"
    assert writes_after == writes_before


def test_backup_tasks_handles_empty_selection_and_syncs_overview(
    project: Path, remote: Path,
) -> None:
    """Empty task_ids or all Tasks uniquely mapped elsewhere succeed without KeyError and sync overview."""
    state = project / ".graphtraj" / "state"
    _operate("task_register", _task("1", title="Elsewhere Only"))

    # Explicit empty selection syncs overview cleanly.
    empty_doc, empty_failed = backup_tasks(state, "owner/repo", task_ids=[])
    assert not empty_failed and empty_doc["outcome"] == "completed"
    assert empty_doc["results"] == []
    assert empty_doc["summary"] == {
        "created": 0, "recreated": 0, "updated": 0, "unchanged": 0, "conflict": 0, "failed": 0,
    }
    assert empty_doc["overview"]["outcome"] == "created"

    # When every local Task is uniquely mapped to another repo, default selection is empty too.
    _, sec_failed = backup_task(state, "1", "owner/other")
    assert not sec_failed
    filtered_doc, filtered_failed = backup_tasks(state, "owner/repo")
    assert not filtered_failed and filtered_doc["outcome"] == "completed"
    assert filtered_doc["results"] == []
    assert filtered_doc["overview"]["outcome"] == "updated"
    assert "owner/other#1" in _issues(remote)[filtered_doc["overview"]["backup"]["issue"]["number"]]["body"]


def test_single_backup_task_auto_cascades_ancestors_neighbors_and_configured_overview(
    project: Path, remote: Path,
) -> None:
    """Single backup_task cascades to mapped ancestors/neighbors, tolerates conflict, and respects overview config."""
    from graphtraj.graph.task_graph import update_task_state

    state = project / ".graphtraj" / "state"
    _operate("task_register", _task("10", title="Root Base"))
    _operate("task_register", _task("1", title="Grandparent", dependencies=["10"]))
    _operate("task_register", _task("2", title="Parent Summary", parent_id="1", dependencies=["10"]))
    _operate("task_register", _task("3", title="Child Leaf", parent_id="2", dependencies=["10"]))
    _operate("task_register", _task("4", title="Downstream Leaf", parent_id="2", dependencies=["3"]))

    # Configure backup.repository after registration (compatible even before Task 730 updates config loader).
    config_path = project / ".graphtraj" / "config.yml"
    config_doc  = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    config_doc["backup"] = {"repository": "owner/repo", "host": "github.com", "overview_issue": True}
    config_path.write_text(yaml.safe_dump(config_doc, sort_keys=False), encoding="utf-8")

    # Map grandparent in owner/other; root base 10, parent 2 and child 3 in owner/repo.
    gp, failed_gp = backup_task(state, "1", "owner/other")
    assert not failed_gp and "overview" not in gp  # Secondary repo must not get an overview Issue!
    assert [
        issue for issue in json.loads(remote.read_text(encoding="utf-8"))["issues"]
        if issue.get("repository") == "owner/other"
        and issue["title"] == "[GraphTraj] Project Task Graph Overview"
    ] == []

    base, failed_base = backup_task(state, "10", "owner/repo")
    assert not failed_base
    assert base["overview"]["outcome"] == "created"
    ov_num = base["overview"]["backup"]["issue"]["number"]

    p, failed_p = backup_task(state, "2", "owner/repo")
    assert not failed_p

    c3, failed_c3 = backup_task(state, "3", "owner/repo")
    assert not failed_c3
    # Creating child 3 cascaded to ancestor 2 AND non-conflicting 1-hop neighbor 10, plus refreshed overview.
    cascaded_ids = {item["task_id"]: item for item in c3["cascaded"]}
    assert cascaded_ids["2"]["outcome"] == "updated"
    assert cascaded_ids["10"]["outcome"] == "updated"
    assert c3["overview"]["outcome"] in ("updated", "unchanged")
    assert "#{0}".format(c3["backup"]["issue"]["number"]) in _issues(remote)[p["backup"]["issue"]["number"]]["body"]
    assert '  T3["⏳ 3 (#{0}) Child Leaf<br/>pending"]'.format(
        c3["backup"]["issue"]["number"],
    ) in _issues(remote)[base["backup"]["issue"]["number"]]["body"]

    # Updating child 3's status cascades into parent 2 and overview.
    update_task_state(state, project, {
        "task_id": "3", "status": "ready", "active_team_ordinal": None,
        "worktree": None, "branch": None, "current_candidate": None,
        "caused_by_event_ids": [], "evidence_refs": ["README.md"],
    })
    updated_c3, failed_u3 = backup_task(state, "3", "owner/repo")
    assert not failed_u3 and updated_c3["outcome"] == "updated"
    assert any(item["task_id"] == "2" and item["outcome"] == "updated" for item in updated_c3["cascaded"])
    assert "| `3` | #{0} | ⏳ `ready` | Child Leaf |".format(
        c3["backup"]["issue"]["number"],
    ) in _issues(remote)[p["backup"]["issue"]["number"]]["body"]

    # If a neighbor has a manual remote conflict, creating child 4 skips that cascade without failing child 4!
    _edit_remote_issue(remote, "owner/repo", c3["backup"]["issue"]["number"], title="Manual Neighbor Edit")
    c4, failed_c4 = backup_task(state, "4", "owner/repo")
    assert not failed_c4 and c4["outcome"] == "created"
    cascaded_c4 = {item["task_id"]: item for item in c4["cascaded"]}
    assert cascaded_c4["2"]["outcome"] == "updated"
    assert cascaded_c4["3"]["outcome"] == "conflict"
    assert _issues(remote)[c3["backup"]["issue"]["number"]]["title"] == "Manual Neighbor Edit"
    assert _issues(remote)[ov_num]["state"] == "open"

    # Cross-repo backup of grandparent 1 still never creates an overview Issue in owner/other.
    gp_again, failed_gp2 = backup_task(state, "1", "owner/other")
    assert not failed_gp2 and "overview" not in gp_again
    assert _issue(remote, "owner/other", 1)["title"] == "Grandparent"


def test_render_displays_live_approved_minutes_and_preserves_zero_extension_output() -> None:
    """Positive approved_minutes shows effective total and extension row; 0 leaves output unchanged."""
    budgeted_body = (
        "---\n"
        "difficulty: medium\n"
        "difficulty_reason: Benchmark run.\n"
        "execution_budget:\n"
        "  estimated_minutes:\n"
        "    implementation: 40\n"
        "    review: 20\n"
        "    total: 60\n"
        "  planned_sessions:\n"
        "    engineer: 1\n"
        "  correction_rounds: 2\n"
        "  estimation_note: Baseline.\n"
        "  on_exceed: Inspect progress.\n"
        "---\n"
        "Run benchmark.\n"
    )
    records = {"7": _record("7", title="Benchmark", status="implementing")}
    task    = {**_task("7", title="Benchmark", body=budgeted_body), "status": "implementing", "active": True}

    baseline_default = _render(task, "m7", records)["body"]
    baseline_zero    = _render(task, "m7", records, approved_minutes=0.0)["body"]
    assert baseline_default == baseline_zero
    assert "| Budget | `60 min` · `2` correction rounds |" in baseline_zero
    assert "Approved extension" not in baseline_zero

    # Whole-number float approved_minutes drops trailing .0 cleanly.
    extended_int = _render(task, "m7", records, approved_minutes=30.0)["body"]
    assert "| Budget | `90 min` (`60 min` + `30 min` approved) · `2` correction rounds |" in extended_int
    lines = extended_int.splitlines()
    est_idx = next(i for i, line in enumerate(lines) if line.startswith("| Estimated minutes |"))
    assert lines[est_idx + 1] == "| Approved extension | +`30 min` (effective total `90 min`) |"

    # Fractional approved_minutes preserves clean decimal display.
    extended_frac = _render(task, "m7", records, approved_minutes=15.5)["body"]
    assert "| Budget | `75.5 min` (`60 min` + `15.5 min` approved) · `2` correction rounds |" in extended_frac
    assert "| Approved extension | +`15.5 min` (effective total `75.5 min`) |" in extended_frac


def test_backup_reads_live_execution_budget_approved_minutes_and_ignores_invalid_files(
    project: Path, remote: Path,
) -> None:
    """backup_task and backup_tasks reflect live execution-budget.yml approved_minutes safely."""
    state = project / ".graphtraj" / "state"
    budgeted_body = (
        "---\n"
        "difficulty: medium\n"
        "difficulty_reason: Long task.\n"
        "execution_budget:\n"
        "  estimated_minutes:\n"
        "    total: 45\n"
        "  planned_sessions:\n"
        "    engineer: 1\n"
        "  correction_rounds: 1\n"
        "  estimation_note: Initial.\n"
        "  on_exceed: Investigate.\n"
        "---\n"
        "Deliver task 1.\n"
    )
    _operate("task_register", _task("1", title="Budgeted Work", body=budgeted_body))

    # Initially no execution-budget.yml exists -> renders baseline 45 min.
    created, failed = backup_task(state, "1", "owner/repo", update_overview=False)
    assert not failed and created["outcome"] == "created"
    issue_num = created["backup"]["issue"]["number"]
    assert "| Budget | `45 min` · `1` correction rounds |" in _issues(remote)[issue_num]["body"]
    assert "Approved extension" not in _issues(remote)[issue_num]["body"]

    # Live execution-budget.yml with approved_minutes: 25 updates the backed-up Issue.
    budget_file = state / "tasks" / "1-task-1" / "execution-budget.yml"
    budget_file.write_text(yaml.safe_dump({"approved_minutes": 25}), encoding="utf-8")
    updated, failed = backup_task(state, "1", "owner/repo", update_overview=False)
    assert not failed and updated["outcome"] == "updated"
    body = _issues(remote)[issue_num]["body"]
    assert "| Budget | `70 min` (`45 min` + `25 min` approved) · `1` correction rounds |" in body
    assert "| Approved extension | +`25 min` (effective total `70 min`) |" in body

    # Batch backup_tasks also picks up updated live approved_minutes.
    budget_file.write_text(yaml.safe_dump({"approved_minutes": 40.5}), encoding="utf-8")
    batch_doc, batch_failed = backup_tasks(state, "owner/repo", task_ids=["1"], include_overview=False)
    assert not batch_failed and batch_doc["summary"]["updated"] == 1
    body_batch = _issues(remote)[issue_num]["body"]
    assert "| Budget | `85.5 min` (`45 min` + `40.5 min` approved) · `1` correction rounds |" in body_batch
    assert "| Approved extension | +`40.5 min` (effective total `85.5 min`) |" in body_batch

    # Boolean / non-positive / symlink execution-budget.yml falls back safely to 0.
    budget_file.write_text(yaml.safe_dump({"approved_minutes": True}), encoding="utf-8")
    _, failed = backup_task(state, "1", "owner/repo", update_overview=False)
    assert not failed
    assert "| Budget | `45 min` · `1` correction rounds |" in _issues(remote)[issue_num]["body"]

    external = project / "external-budget.yml"
    external.write_text(yaml.safe_dump({"approved_minutes": 99}), encoding="utf-8")
    budget_file.unlink()
    budget_file.symlink_to(external)
    unchanged, failed = backup_task(state, "1", "owner/repo", update_overview=False)
    assert not failed and unchanged["outcome"] == "unchanged"
    assert "| Budget | `45 min` · `1` correction rounds |" in _issues(remote)[issue_num]["body"]
