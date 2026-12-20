"""Local Tasks back up one way to explicitly mapped GitHub Issues."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from click.testing import CliRunner

from graphtraj.graph.github_backup import _progress, _render
from graphtraj.interfaces import gateway
from graphtraj.interfaces.cli import graphtraj
from test_task_graph import _artifacts

# A stand-in for ``gh api`` that keeps Issues of several repositories in a JSON file.
# Issues without a ``repository`` belong to owner/repo; numbers repeat across
# repositories while ids stay unique. ``parents`` maps a child to its parent as a
# bare number in owner/repo and as ``owner/name#N`` elsewhere.
# ``mode`` selects offline failure or a creation whose response is lost; an
# Issue with ``error`` answers it (e.g. deleted, HTTP 410) and is not listed.
_FAKE_GH = '''
import json, os, sys
from urllib.parse import urlsplit, parse_qs

path  = os.environ["FAKE_GH_STATE"]
state = json.load(open(path))
args  = sys.argv[1:]
method, target = args[args.index("--method") + 1], args[args.index("--method") + 2]
payload = json.load(sys.stdin) if "--input" in args else None
state["requests"].append({"method": method, "target": target, "payload": payload,
                          "environment": dict(os.environ)})

def finish(document, code=0):
    json.dump(state, open(path, "w"))
    if code:
        sys.stderr.write(document)
    else:
        sys.stdout.write(json.dumps(document))
    sys.exit(code)

def where(issue):
    return issue.get("repository", "owner/repo")

def ref(issue):
    return issue["number"] if where(issue) == "owner/repo" else "%s#%d" % (where(issue), issue["number"])

def find(repository, number):
    return next(issue for issue in issues if (where(issue), issue["number"]) == (repository, number))

if state["mode"] == "offline":
    finish("error connecting to api.github.com", 1)
url    = urlsplit(target)
parts  = url.path.split("/")
issues = state["issues"]
repo   = "/".join(parts[1:3])
here   = [issue for issue in issues if where(issue) == repo]
if len(parts) == 6:
    # Sub-issue endpoints: GET .../{child}/parent, POST .../{parent}/sub_issues
    # (optionally replace_parent) and DELETE .../{parent}/sub_issue.
    parents = state.setdefault("parents", {})
    if method in ("DELETE", "POST"):
        child  = next(issue for issue in issues if issue["id"] == payload["sub_issue_id"])
        parent = find(repo, int(parts[4]))
    if method == "DELETE":
        assert parents.get(str(ref(child))) == ref(parent), "not a Sub-issue of this parent"
        del parents[str(ref(child))]
        finish(parent)
    if method == "POST":
        if payload.get("replace_parent"):
            parents.pop(str(ref(child)), None)
        assert str(ref(child)) not in parents, "GitHub rejects a second parent"
        parents[str(ref(child))] = ref(parent)
        finish(parent)
    key = str(ref(find(repo, int(parts[4]))))
    if key not in parents:
        finish("gh: Not Found (HTTP 404)", 1)
    value = parents[key]
    if isinstance(value, int):
        finish(find("owner/repo", value))
    finish(find(value.split("#")[0], int(value.split("#")[1])))
if method == "POST":
    number = max([issue["number"] for issue in here] + [0]) + 1
    serial = len(issues) + 1
    issue  = {"number": number, "id": 9000 + serial, "node_id": "I_%d" % serial,
              "html_url": "https://github.com/%s/%s/issues/%d" % (parts[1], parts[2], number),
              "title": payload["title"], "body": payload["body"], "state": "open"}
    if repo != "owner/repo":
        issue["repository"] = repo
    issues.append(issue)
    if state["mode"] == "lose-create-response":
        state["mode"] = "online"
        finish("connection reset", 1)
    finish(issue)
if len(parts) == 4:
    query = parse_qs(url.query)
    assert query["state"] == ["all"] and query["since"]
    finish(sorted([issue for issue in here if "error" not in issue], key=lambda issue: -issue["number"]))
issue = find(repo, int(parts[4]))
if "error" in issue:
    finish(issue["error"], 1)
if method == "PATCH":
    issue.update(payload)
finish(issue)
'''


@pytest.fixture
def remote(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Install the fake ``gh`` with 42 unrelated Issues, including an external #42."""
    executable = tmp_path / "bin" / "gh"
    executable.parent.mkdir()
    executable.write_text("#!{0}\n{1}".format(sys.executable, _FAKE_GH), encoding="utf-8")
    executable.chmod(0o755)
    issues = [{
        "number": number, "id": number, "node_id": "X_%d" % number,
        "html_url": "https://github.com/owner/repo/issues/%d" % number,
        "title": "Backup this task" if number == 42 else "External bug %d" % number,
        "body": "Reported by a user.", "state": "open",
    } for number in range(1, 43)]
    path = tmp_path / "remote.json"
    path.write_text(json.dumps({"issues": issues, "mode": "online", "requests": []}))
    monkeypatch.setenv("FAKE_GH_STATE", str(path))
    monkeypatch.setenv("PATH", "{0}:{1}".format(executable.parent, "/usr/bin:/bin"))
    return path


@pytest.fixture
def project(temporary_git_repository: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Configure a project with local Task 42 registered through the public entry."""
    project = temporary_git_repository
    config  = project / ".graphtraj" / "config.yml"
    config.parent.mkdir()
    config.write_text(yaml.safe_dump({
        "version": 1,
        "paths": {"project_root": ".", "docs": "docs",
                  "agent_worktrees": ".graphtraj/worktrees", "state": ".graphtraj/state"},
        "agent_runner": {"dispatch_depth": 1, "max_concurrency": 2},
    }), encoding="utf-8")
    monkeypatch.chdir(project)
    _operate("task_register", _task())
    return project


def _task(**facts: Any) -> dict[str, Any]:
    """Return local Task 42's complete definition."""
    definition = {
        "task_id": "42", "task_name": "backup-this-task", "source": "local:42",
        "title": "Backup this task", "body": "Deliver the backup.\n", "dependencies": [],
        "schema_version": 2, "parent_id": None, "disposition": "active",
        "replaced_by": [], "retirement_reason": None, **facts,
    }
    return {"dependency_artifacts": _artifacts(definition["dependencies"]), **definition}


def _operate(feature: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Execute one local public operation and require success."""
    result = gateway.handle_request({"action": "execute", "feature": feature, "arguments": arguments})
    assert not result.failed, result.document
    return result.document


def _revise(**facts: Any) -> None:
    """Revise local Task 42 from its current definition."""
    current = next(task for task in _operate("task_graph", {})["tasks"] if task["task_id"] == "42")
    _operate("task_revise", {
        "product_preserving": True, "caused_by_event_ids": [],
        "evidence_refs": ["README.md"],
        "tasks": [{**_task(**facts), "current_definition": current["current_definition"]}],
    })


def _backup(*options: str) -> tuple[int, dict[str, Any]]:
    """Run the public backup command and return its exit code and document."""
    result = CliRunner().invoke(graphtraj.main, ["task", "backup", "--task-id", "42", *options])
    return result.exit_code, yaml.safe_load(result.output.split("Error:")[0])


def _issues(remote: Path) -> dict[int, dict[str, Any]]:
    """Return the fake repository's Issues by number."""
    return {issue["number"]: issue for issue in json.loads(remote.read_text())["issues"]}


def _set_mode(remote: Path, mode: str) -> None:
    """Switch the fake remote between online, offline and lost creation responses."""
    document = json.loads(remote.read_text())
    document["mode"] = mode
    remote.write_text(json.dumps(document))


def test_backup_maps_task_42_to_a_new_remote_number_and_retries_idempotently(
    project: Path, remote: Path,
) -> None:
    """External #42 with the same title is neither matched nor modified."""
    external = _issues(remote)[42]

    code, created = _backup("--repository", "owner/repo")
    code_again, again = _backup("--repository", "owner/repo")

    assert (code, created["outcome"], code_again, again["outcome"]) == (0, "created", 0, "unchanged")
    backup = created["backup"]
    assert (backup["task_id"], backup["adapter"], backup["host"], backup["repository"]) == (
        "42", "github", "github.com", "owner/repo")
    assert backup["issue"] == {"number": 43, "id": 9043, "node_id": "I_43",
                               "url": "https://github.com/owner/repo/issues/43"}
    assert len(_issues(remote)) == 43 and _issues(remote)[42] == external
    stored = yaml.safe_load((project / ".graphtraj/state/task-backups.yml").read_text())
    assert stored["backups"] == [again["backup"]]

    # A second repository is a separate explicit mapping for the same Task.
    code, other = _backup("--repository", "owner/mirror")
    assert (code, other["outcome"], other["backup"]["repository"]) == (0, "created", "owner/mirror")
    assert len(yaml.safe_load((project / ".graphtraj/state/task-backups.yml").read_text())["backups"]) == 2


def test_retry_after_lost_creation_response_adopts_the_marked_issue(
    project: Path, remote: Path,
) -> None:
    """The creation intent is durable, so retrying finds the Issue instead of duplicating it."""
    _set_mode(remote, "lose-create-response")

    code, failed = _backup("--repository", "owner/repo")
    assert (code, failed["outcome"], failed["backup"]["issue"]) == (1, "failed", None)
    assert "connection reset" in failed["backup"]["last_error"]["message"]

    code, retried = _backup("--repository", "owner/repo")
    assert (code, retried["outcome"], retried["backup"]["issue"]["number"]) == (0, "created", 43)
    assert retried["backup"]["last_error"] is None
    assert len(_issues(remote)) == 43


def test_offline_backup_never_blocks_local_tasks_and_succeeds_after_recovery(
    project: Path, remote: Path,
) -> None:
    """Failures are recorded on the mapping; local operations continue unchanged."""
    _set_mode(remote, "offline")
    code, failed = _backup("--repository", "owner/repo")
    assert (code, failed["outcome"]) == (1, "failed")

    _operate("task_update", {"task_id": "42", "status": "ready", "active_team_ordinal": None,
                             "worktree": None, "branch": None, "current_candidate": None,
                             "caused_by_event_ids": [], "evidence_refs": ["README.md"]})
    stored = yaml.safe_load((project / ".graphtraj/state/task-backups.yml").read_text())
    assert "error connecting" in stored["backups"][0]["last_error"]["message"]

    _set_mode(remote, "online")
    code, recovered = _backup("--repository", "owner/repo")
    assert (code, recovered["outcome"]) == (0, "created")
    assert "| Status | ⏳ `ready` |" in _issues(remote)[43]["body"]
    assert len(_issues(remote)) == 43


def test_remote_edits_are_reported_and_only_overwritten_after_confirmation(
    project: Path, remote: Path,
) -> None:
    """Conflicts return differences; the local Task stays authoritative."""
    _backup("--repository", "owner/repo")
    document = json.loads(remote.read_text())
    edited   = next(issue for issue in document["issues"] if issue["number"] == 43)
    edited.update(title="Edited remotely", state="closed")
    remote.write_text(json.dumps(document))
    _revise(title="Backup this task locally")

    code, conflict = _backup("--repository", "owner/repo")
    assert (code, conflict["outcome"]) == (1, "conflict")
    assert conflict["differences"] == {
        "title": {"published": "Backup this task", "remote": "Edited remotely",
                  "local": "Backup this task locally"},
        "state": {"published": "open", "remote": "closed", "local": "open"},
    }
    local = next(task for task in _operate("task_graph", {})["tasks"] if task["task_id"] == "42")
    assert (local["title"], local["status"]) == ("Backup this task locally", "pending")
    assert _issues(remote)[43]["title"] == "Edited remotely"

    code, confirmed = _backup("--repository", "owner/repo",
                              "--confirm-remote", conflict["remote_digest"])
    assert (code, confirmed["outcome"]) == (0, "updated")
    assert (_issues(remote)[43]["title"], _issues(remote)[43]["state"]) == (
        "Backup this task locally", "open")

    # Cancelling the local Task closes its remote copy on the next backup.
    _revise(disposition="cancelled", retirement_reason="No longer needed.")
    code, closed = _backup("--repository", "owner/repo")
    assert (code, closed["outcome"], _issues(remote)[43]["state"]) == (0, "updated", "closed")


def test_backup_publishes_only_task_fields_without_credentials_or_sessions(
    project: Path, remote: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Session files and token values in the environment never enter remote payloads."""
    monkeypatch.setenv("GITHUB_TOKEN", "token-value-never-published")
    session = project / ".graphtraj/state/sessions/one/session.sqlite3"
    session.parent.mkdir(parents=True)
    session.write_text("Session transcript never published")

    _backup("--repository", "owner/repo")

    requests = json.loads(remote.read_text())["requests"]
    payloads = [request["payload"] for request in requests if request["payload"] is not None]
    assert [set(payload) for payload in payloads] == [{"title", "body"}]
    published = json.dumps(payloads)
    assert "token-value-never-published" not in published
    assert "Session transcript" not in published
    assert payloads[0]["body"].endswith("---\n\nDeliver the backup.\n")
    # gh itself still receives the standard credential variable.
    assert requests[0]["environment"]["GITHUB_TOKEN"] == "token-value-never-published"


def _register_summary() -> None:
    """Register local summary 1 with children 2 and 3, where 3 depends on 2.

    The summary and its first child consume the project's existing Task 42.
    """
    _operate("task_register", _task(task_id="1", task_name="summary", title="Summary",
                                    dependencies=["42"]))
    _operate("task_register", _task(task_id="2", task_name="first", title="First", parent_id="1",
                                    dependencies=["42"]))
    _operate("task_register", _task(task_id="3", task_name="second", title="Second",
                                    parent_id="1", dependencies=["2"]))


def _backup_task(task_id: str, *options: str, repository: str = "owner/repo") -> dict[str, Any]:
    """Back up one local Task to ``repository`` (default owner/repo) and require success."""
    result = CliRunner().invoke(graphtraj.main, [
        "task", "backup", "--task-id", task_id, "--repository", repository, *options])
    assert result.exit_code == 0, result.output
    return yaml.safe_load(result.output)


def _sub_issue_writes(remote: Path) -> list[dict[str, Any]]:
    """Return the fake remote's Sub-issue creation requests."""
    return [request for request in json.loads(remote.read_text())["requests"]
            if request["target"].endswith("/sub_issues")]


def test_sub_issues_follow_mappings_not_local_ids_and_repeat_without_writes(
    project: Path, remote: Path,
) -> None:
    """Local 1/2/3 map to remote #44/#43/#45; repeated backups neither duplicate nor move."""
    _register_summary()

    child = _backup_task("2")
    assert child["hierarchy"] == [{"parent": "1", "child": "2", "outcome": "pending"}]
    summary = _backup_task("1")
    # Only the mapped child is linked; unmapped Task 3 gets no Issue.
    assert summary["hierarchy"] == [{"parent": "1", "child": "2", "outcome": "linked"}]
    assert len(_issues(remote)) == 44
    later = _backup_task("3")
    assert later["hierarchy"] == [{"parent": "1", "child": "3", "outcome": "linked"}]

    numbers = {task_id: _backup_task(task_id)["backup"]["issue"]["number"] for task_id in "123"}
    assert numbers == {"1": 44, "2": 43, "3": 45}
    assert json.loads(remote.read_text())["parents"] == {"43": 44, "45": 44}
    assert [request["payload"] for request in _sub_issue_writes(remote)] == [
        {"sub_issue_id": 9043}, {"sub_issue_id": 9045}]
    again = _backup_task("1")
    assert (again["outcome"], [entry["outcome"] for entry in again["hierarchy"]]) == (
        "unchanged", ["unchanged", "unchanged"])
    assert len(_sub_issue_writes(remote)) == 2 and len(_issues(remote)) == 45

    # The summary body follows local progress: cancelling 3 leaves one required child.
    body = _issues(remote)[44]["body"]
    assert "Integrated required children: 0 / 2" in body
    assert '  T2 -->|"delivered module of Task 2"| T3' in body
    assert "Legend:" in body and 'T2["⏳ 2 (#43) First<br/>pending"]' in body
    assert "| `2` | #43 | ⏳ `pending` | First |" in body
    _operate("task_revise", {
        "product_preserving": True, "caused_by_event_ids": [], "evidence_refs": ["README.md"],
        "tasks": [{**_task(task_id="3", task_name="second", title="Second", parent_id="1",
                           dependencies=["2"], disposition="cancelled",
                           retirement_reason="Not needed."),
                   "current_definition": next(task for task in _operate("task_graph", {})["tasks"]
                                              if task["task_id"] == "3")["current_definition"]}],
    })
    assert _backup_task("1")["outcome"] == "updated"
    body = _issues(remote)[44]["body"]
    assert "Integrated required children: 0 / 1" in body
    assert 'T3["➖ 3 (#45) Second<br/>cancelled"]' in body


def test_other_remote_parent_is_reported_and_never_moved_or_imported(
    project: Path, remote: Path,
) -> None:
    """A child already under external #1 keeps that parent; local records stay unchanged."""
    _register_summary()
    _backup_task("2")
    document = json.loads(remote.read_text())
    document["parents"] = {"43": 1}
    remote.write_text(json.dumps(document))

    summary = _backup_task("1")
    assert summary["hierarchy"] == [{
        "parent": "1", "child": "2", "outcome": "other-parent",
        "expected_parent_issue": 44, "remote_parent_issue": 1,
    }]
    assert _backup_task("2")["hierarchy"][0]["outcome"] == "other-parent"
    assert json.loads(remote.read_text())["parents"] == {"43": 1}
    assert _sub_issue_writes(remote) == []
    local = {task["task_id"]: task for task in _operate("task_graph", {})["tasks"]}
    assert (local["2"]["parent_id"], local["2"]["status"]) == ("1", "pending")


_FIRST  = {"task_id": "2", "task_name": "first", "title": "First", "dependencies": ["42"]}
_SECOND = {"task_id": "3", "task_name": "second", "title": "Second", "dependencies": ["2"]}


def _reparent(definition: dict[str, Any], parent_id: str | None) -> None:
    """Change one local Task's parent through the public revision operation."""
    current = next(task for task in _operate("task_graph", {})["tasks"]
                   if task["task_id"] == definition["task_id"])
    _operate("task_revise", {
        "product_preserving": True, "caused_by_event_ids": [], "evidence_refs": ["README.md"],
        "tasks": [{**_task(**definition, parent_id=parent_id),
                   "current_definition": current["current_definition"]}],
    })


def _hierarchy_writes(remote: Path) -> list[dict[str, Any]]:
    """Return every Sub-issue write (link, move or unlink) the fake remote received."""
    return [request for request in json.loads(remote.read_text())["requests"]
            if request["method"] in ("POST", "DELETE") and "/sub_issue" in request["target"]]


def test_task_without_local_parent_is_detached_from_its_mapped_remote_parent(
    project: Path, remote: Path,
) -> None:
    """Revising 2 to no parent unlinks #43 from #44 once; local records stay as revised."""
    _register_summary()
    _backup_task("2")
    _backup_task("1")
    assert json.loads(remote.read_text())["parents"] == {"43": 44}

    _reparent(_FIRST, None)
    detached = _backup_task("2")
    assert detached["hierarchy"] == [{
        "parent": None, "child": "2", "outcome": "unlinked",
        "previous_parent": "1", "previous_parent_issue": 44,
    }]
    assert json.loads(remote.read_text())["parents"] == {}
    assert _hierarchy_writes(remote)[-1]["method"] == "DELETE"
    assert _hierarchy_writes(remote)[-1]["target"] == "repos/owner/repo/issues/44/sub_issue"
    assert _hierarchy_writes(remote)[-1]["payload"] == {"sub_issue_id": 9043}

    writes = len(_hierarchy_writes(remote))
    assert _backup_task("2")["hierarchy"] == []
    assert _backup_task("1")["hierarchy"] == []
    assert len(_hierarchy_writes(remote)) == writes
    local = {task["task_id"]: task for task in _operate("task_graph", {})["tasks"]}
    assert local["2"]["parent_id"] is None


def test_child_reparented_to_another_mapped_summary_is_moved_once(
    project: Path, remote: Path,
) -> None:
    """Both the child's backup and the new summary's backup move a child from a mapped parent."""
    _register_summary()
    _operate("task_register", _task(task_id="4", task_name="other", title="Other summary",
                                    dependencies=["42"]))
    numbers = {key: _backup_task(key)["backup"]["issue"]["number"] for key in "2314"}
    assert json.loads(remote.read_text())["parents"] == {
        str(numbers["2"]): numbers["1"], str(numbers["3"]): numbers["1"]}

    _reparent(_FIRST, "4")
    _reparent(_SECOND, "4")
    moved = _backup_task("2")
    assert moved["hierarchy"] == [{
        "parent": "4", "child": "2", "outcome": "moved",
        "previous_parent": "1", "previous_parent_issue": numbers["1"],
    }]
    summary = _backup_task("4")
    assert summary["hierarchy"] == [
        {"parent": "4", "child": "2", "outcome": "unchanged"},
        {"parent": "4", "child": "3", "outcome": "moved",
         "previous_parent": "1", "previous_parent_issue": numbers["1"]},
    ]
    assert json.loads(remote.read_text())["parents"] == {
        str(numbers["2"]): numbers["4"], str(numbers["3"]): numbers["4"]}
    moves = [request["payload"] for request in _hierarchy_writes(remote)][-2:]
    assert moves == [{"sub_issue_id": 9000 + numbers["2"], "replace_parent": True},
                     {"sub_issue_id": 9000 + numbers["3"], "replace_parent": True}]

    writes = len(_hierarchy_writes(remote))
    again  = _backup_task("4")
    assert [entry["outcome"] for entry in again["hierarchy"]] == ["unchanged", "unchanged"]
    assert _backup_task("1")["hierarchy"] == []
    assert len(_hierarchy_writes(remote)) == writes


def test_task_without_local_parent_under_an_external_issue_is_only_reported(
    project: Path, remote: Path,
) -> None:
    """External #1 is not a mapped Task, so #43 stays under it and nothing is written."""
    _backup_task("42")
    document = json.loads(remote.read_text())
    document["parents"] = {"43": 1}
    remote.write_text(json.dumps(document))

    reported = _backup_task("42")
    assert reported["hierarchy"] == [{
        "parent": None, "child": "42", "outcome": "other-parent", "remote_parent_issue": 1}]
    assert json.loads(remote.read_text())["parents"] == {"43": 1}
    assert _hierarchy_writes(remote) == []


def _parents(remote: Path) -> dict[str, Any]:
    """Return the fake remote's child-to-parent relations (other repositories as owner/name#N)."""
    return json.loads(remote.read_text()).get("parents", {})


def _issue(remote: Path, repository: str, number: int) -> dict[str, Any]:
    """Return one Issue of the fake remote; numbers repeat across repositories."""
    return next(issue for issue in json.loads(remote.read_text())["issues"]
                if (issue.get("repository", "owner/repo"), issue["number"]) == (repository, number))


def test_cross_repository_sub_issues_link_once_and_mark_the_summary(
    project: Path, remote: Path,
) -> None:
    """Summary 1 in owner/other#1 links children #43/#44 of owner/repo, whose own #1 is external."""
    _register_summary()
    assert _backup_task("2")["hierarchy"] == [{"parent": "1", "child": "2", "outcome": "pending"}]

    summary = _backup_task("1", repository="owner/other")
    assert summary["backup"]["issue"]["url"] == "https://github.com/owner/other/issues/1"
    assert summary["hierarchy"] == [
        {"parent": "1", "child": "2", "outcome": "linked", "child_repository": "owner/repo"}]
    later = _backup_task("3")
    assert later["hierarchy"] == [
        {"parent": "1", "child": "3", "outcome": "linked", "parent_repository": "owner/other"}]
    assert _parents(remote) == {"43": "owner/other#1", "44": "owner/other#1"}
    assert [(request["target"], request["payload"]) for request in _hierarchy_writes(remote)] == [
        ("repos/owner/other/issues/1/sub_issues", {"sub_issue_id": 9043}),
        ("repos/owner/other/issues/1/sub_issues", {"sub_issue_id": 9045}),
    ]

    # Auto-cascade already refreshed summary 1 in owner/other when child 3 was created.
    assert _backup_task("1", repository="owner/other")["outcome"] == "unchanged"
    body = _issue(remote, "owner/other", 1)["body"]
    assert 'T2["⏳ 2 First<br/>pending<br/>owner/repo#43"]' in body
    assert 'T3["⏳ 3 Second<br/>pending<br/>owner/repo#44"]' in body
    assert "Integrated required children: 0 / 2" in body
    assert '  T2 -->|"delivered module of Task 2"| T3' in body

    writes = len(_hierarchy_writes(remote))
    again  = _backup_task("1", repository="owner/other")
    assert again["outcome"] == "unchanged"
    assert again["hierarchy"] == [
        {"parent": "1", "child": "2", "outcome": "unchanged", "child_repository": "owner/repo"},
        {"parent": "1", "child": "3", "outcome": "unchanged", "child_repository": "owner/repo"},
    ]
    assert _backup_task("2")["hierarchy"] == [
        {"parent": "1", "child": "2", "outcome": "unchanged", "parent_repository": "owner/other"}]
    assert len(_hierarchy_writes(remote)) == writes and len(_issues(remote)) == 44


def test_cross_repository_child_is_moved_in_both_directions_once(
    project: Path, remote: Path,
) -> None:
    """2 moves from owner/repo#43 to owner/other#1 and back, each time with one replacing write."""
    _register_summary()
    _operate("task_register", _task(task_id="4", task_name="other", title="Other summary",
                                    dependencies=["42"]))
    _backup_task("1")
    assert _backup_task("2")["hierarchy"][0]["outcome"] == "linked"
    assert _backup_task("4", repository="owner/other")["backup"]["issue"]["number"] == 1
    assert _parents(remote) == {"44": 43}

    _reparent(_FIRST, "4")
    moved = _backup_task("2")
    assert moved["hierarchy"] == [{
        "parent": "4", "child": "2", "outcome": "moved", "parent_repository": "owner/other",
        "previous_parent": "1", "previous_parent_issue": 43,
    }]
    assert _parents(remote) == {"44": "owner/other#1"}
    assert (_hierarchy_writes(remote)[-1]["target"], _hierarchy_writes(remote)[-1]["payload"]) == (
        "repos/owner/other/issues/1/sub_issues", {"sub_issue_id": 9044, "replace_parent": True})
    writes = len(_hierarchy_writes(remote))
    assert _backup_task("4", repository="owner/other")["hierarchy"] == [
        {"parent": "4", "child": "2", "outcome": "unchanged", "child_repository": "owner/repo"}]
    assert _backup_task("1")["hierarchy"] == []
    assert len(_hierarchy_writes(remote)) == writes

    _reparent(_FIRST, "1")
    back = _backup_task("1")
    assert back["hierarchy"] == [{
        "parent": "1", "child": "2", "outcome": "moved", "previous_parent": "4",
        "previous_parent_issue": 1, "previous_parent_repository": "owner/other",
    }]
    assert _parents(remote) == {"44": 43}
    assert (_hierarchy_writes(remote)[-1]["target"], _hierarchy_writes(remote)[-1]["payload"]) == (
        "repos/owner/repo/issues/43/sub_issues", {"sub_issue_id": 9044, "replace_parent": True})
    assert _backup_task("2")["hierarchy"][0]["outcome"] == "unchanged"
    assert len(_hierarchy_writes(remote)) == writes + 1


def test_cross_repository_parent_is_detached_on_its_own_repository(
    project: Path, remote: Path,
) -> None:
    """Without a local parent, #43 leaves owner/other#1 through that repository's endpoint."""
    _register_summary()
    _backup_task("1", repository="owner/other")
    _backup_task("2")
    assert _parents(remote) == {"43": "owner/other#1"}

    _reparent(_FIRST, None)
    detached = _backup_task("2")
    assert detached["hierarchy"] == [{
        "parent": None, "child": "2", "outcome": "unlinked", "previous_parent": "1",
        "previous_parent_issue": 1, "previous_parent_repository": "owner/other",
    }]
    assert _parents(remote) == {}
    last = _hierarchy_writes(remote)[-1]
    assert (last["method"], last["target"], last["payload"]) == (
        "DELETE", "repos/owner/other/issues/1/sub_issue", {"sub_issue_id": 9044})

    writes = len(_hierarchy_writes(remote))
    assert _backup_task("2")["hierarchy"] == []
    assert _backup_task("1", repository="owner/other")["hierarchy"] == []
    assert len(_hierarchy_writes(remote)) == writes


def test_same_number_in_another_repository_is_not_mistaken_for_a_mapped_parent(
    project: Path, remote: Path,
) -> None:
    """#43 under external owner/repo#1 is not under mapped owner/other#1; nothing is written."""
    _register_summary()
    _backup_task("2")
    document = json.loads(remote.read_text())
    document["parents"] = {"43": 1}
    remote.write_text(json.dumps(document))

    summary = _backup_task("1", repository="owner/other")
    assert summary["hierarchy"] == [{
        "parent": "1", "child": "2", "outcome": "other-parent", "child_repository": "owner/repo",
        "expected_parent_issue": 1, "remote_parent_issue": 1, "remote_parent_repository": "owner/repo",
    }]
    assert _backup_task("2")["hierarchy"] == [{
        "parent": "1", "child": "2", "outcome": "other-parent", "parent_repository": "owner/other",
        "expected_parent_issue": 1, "remote_parent_issue": 1,
    }]
    assert _parents(remote) == {"43": 1} and _hierarchy_writes(remote) == []


def test_task_without_parent_under_an_external_issue_of_another_repository_is_only_reported(
    project: Path, remote: Path,
) -> None:
    """External owner/other#1 is reported with its repository and left in place."""
    document = json.loads(remote.read_text())
    document["issues"].append({
        "repository": "owner/other", "number": 1, "id": 500, "node_id": "X_500",
        "html_url": "https://github.com/owner/other/issues/1", "title": "External epic",
        "body": "Kept by a user.", "state": "open"})
    remote.write_text(json.dumps(document))
    _backup_task("42")
    document = json.loads(remote.read_text())
    document["parents"] = {"43": "owner/other#1"}
    remote.write_text(json.dumps(document))

    assert _backup_task("42")["hierarchy"] == [{
        "parent": None, "child": "42", "outcome": "other-parent",
        "remote_parent_issue": 1, "remote_parent_repository": "owner/other"}]
    assert _parents(remote) == {"43": "owner/other#1"} and _hierarchy_writes(remote) == []


def test_parent_on_another_host_stays_pending_and_an_ambiguous_parent_writes_nothing(
    project: Path, remote: Path,
) -> None:
    """One same-host mapping, preferring the backed-up repository, is an endpoint; else nothing is written."""
    _register_summary()
    _backup_task("1", "--host", "ghe.example.com", repository="owner/other")
    assert _backup_task("2")["hierarchy"] == [{"parent": "1", "child": "2", "outcome": "pending"}]
    assert _backup_task("1", "--host", "ghe.example.com", repository="owner/other")["hierarchy"] == []
    assert _hierarchy_writes(remote) == []

    # Task 1's only github.com mapping, in another repository, is the parent.
    assert _backup_task("1", repository="owner/other")["hierarchy"] == [
        {"parent": "1", "child": "2", "outcome": "linked", "child_repository": "owner/repo"}]
    # A second one in yet another repository makes the choice ambiguous: the
    # existing link stays, the child reports pending and no backup writes.
    writes = len(_hierarchy_writes(remote))
    assert _backup_task("1", repository="owner/third")["hierarchy"] == []
    assert _backup_task("1", repository="owner/other")["hierarchy"] == []
    assert _backup_task("2")["hierarchy"] == [{"parent": "1", "child": "2", "outcome": "pending"}]
    assert len(_hierarchy_writes(remote)) == writes and _parents(remote) == {"43": "owner/other#2"}

    # A mapping in the child's own repository is preferred and takes the child over once.
    assert _backup_task("1")["hierarchy"] == [{
        "parent": "1", "child": "2", "outcome": "moved", "previous_parent": "1",
        "previous_parent_issue": 2, "previous_parent_repository": "owner/other"}]
    assert _backup_task("2")["hierarchy"] == [{"parent": "1", "child": "2", "outcome": "unchanged"}]
    assert _backup_task("1", repository="owner/other")["hierarchy"] == []
    assert _parents(remote) == {"43": 44} and len(_hierarchy_writes(remote)) == writes + 1


_DELETED = "gh: This issue was deleted (HTTP 410)"


def _answer(remote: Path, number: int, error: str) -> None:
    """Make owner/repo#``number`` answer ``error``; a deletion also ends its Sub-issue relations."""
    document = json.loads(remote.read_text())
    next(issue for issue in document["issues"] if issue["number"] == number
         and "repository" not in issue)["error"] = error
    if "HTTP 410" in error:
        document["parents"] = {child: parent for child, parent in document.get("parents", {}).items()
                               if number not in (int(child), parent)}
    remote.write_text(json.dumps(document))


def _creations(remote: Path) -> int:
    """Return how many Issues the fake remote was asked to create."""
    return len([request for request in json.loads(remote.read_text())["requests"]
                if request["method"] == "POST" and request["target"].endswith("/issues")])


def test_deleted_issue_is_recreated_and_its_sub_issue_relations_restored(
    project: Path, remote: Path,
) -> None:
    """Deleted child #43 and then summary #44 are replaced by #46 and #47, relinked once."""
    _register_summary()
    numbers = {key: _backup_task(key)["backup"]["issue"]["number"] for key in "213"}
    assert numbers == {"2": 43, "1": 44, "3": 45} and _parents(remote) == {"43": 44, "45": 44}

    _answer(remote, 43, _DELETED)
    child = _backup_task("2")
    assert (child["outcome"], child["replaced_issue"]) == (
        "recreated", {"number": 43, "url": "https://github.com/owner/repo/issues/43"})
    assert child["backup"]["issue"]["number"] == 46 and "replaced_issue" not in child["backup"]
    assert child["hierarchy"] == [{"parent": "1", "child": "2", "outcome": "linked"}]
    assert "marker=" + child["backup"]["marker"] in _issues(remote)[46]["body"]
    assert _parents(remote) == {"45": 44, "46": 44}

    again = _backup_task("2")
    assert (again["outcome"], again["hierarchy"][0]["outcome"]) == ("unchanged", "unchanged")
    assert "replaced_issue" not in again

    # A deleted summary is recreated and its mapped children placed under it.
    _answer(remote, 44, _DELETED)
    summary = _backup_task("1")
    assert (summary["outcome"], summary["replaced_issue"]["number"]) == ("recreated", 44)
    assert summary["backup"]["issue"]["number"] == 47
    assert summary["hierarchy"] == [{"parent": "1", "child": "2", "outcome": "linked"},
                                    {"parent": "1", "child": "3", "outcome": "linked"}]
    assert _parents(remote) == {"45": 47, "46": 47} and _creations(remote) == 5


def test_lost_recreation_response_is_adopted_on_retry_without_a_second_issue(
    project: Path, remote: Path,
) -> None:
    """The recreation intent is saved before creating, so the retry finds the one new Issue."""
    old = _backup_task("42")["backup"]
    _answer(remote, 43, _DELETED)
    _set_mode(remote, "lose-create-response")

    code, failed = _backup("--repository", "owner/repo")
    assert (code, failed["outcome"], failed["backup"]["issue"]) == (1, "failed", None)
    assert failed["backup"]["replaced_issue"]["number"] == 43
    assert failed["backup"]["marker"] != old["marker"]

    code, retried = _backup("--repository", "owner/repo")
    assert (code, retried["outcome"], retried["replaced_issue"]["number"]) == (0, "recreated", 43)
    assert retried["backup"]["issue"]["number"] == 44 and retried["backup"]["last_error"] is None
    assert _backup_task("42")["outcome"] == "unchanged"
    assert _creations(remote) == 2 and len(_issues(remote)) == 44


@pytest.mark.parametrize("error", ["gh: Not Found (HTTP 404)", "gh: Resource not accessible (HTTP 403)"])
def test_other_errors_on_the_mapped_issue_still_fail_without_creating(
    project: Path, remote: Path, error: str,
) -> None:
    """Only a deletion answer recreates; other errors keep the mapping and create nothing."""
    mapping = _backup_task("42")["backup"]
    _answer(remote, 43, error)

    code, failed = _backup("--repository", "owner/repo")
    assert (code, failed["outcome"]) == (1, "failed")
    assert failed["error"] == "gh api GET repos/owner/repo/issues/43 failed: " + error
    assert {key: failed["backup"][key] for key in ("marker", "issue", "published")} == {
        key: mapping[key] for key in ("marker", "issue", "published")}
    assert "replaced_issue" not in failed["backup"] and _creations(remote) == 1


def test_progress_counts_only_active_children_and_marks_each_state() -> None:
    """Completed children count even when a current view would fold them; inputs are context only."""
    def record(title: str, status: str, disposition: str = "active",
               dependencies: tuple[str, ...] = (), artifacts: dict[str, str] | None = None,
               ) -> dict[str, Any]:
        return {"title": title, "status": status, "disposition": disposition,
                "dependencies": list(dependencies), "dependency_artifacts": artifacts or {}}

    # Task 7 records what it consumes from 5 only, as a legacy Task may.
    records = {
        "5": record("done", "integrated"), "6": record("old", "implementing", "superseded"),
        "7": record('new "x"', "reviewing", dependencies=("5", "99"),
                    artifacts={"5": 'api.py "load" | <T> [v2] #1 `x`'}),
        "8": record("wait", "ready"), "99": record("base", "integrated"),
    }
    lines = _progress(records, ["5", "6", "7", "8"])
    assert "Integrated required children: 1 / 3" in lines
    assert lines[lines.index("flowchart LR") + 1:lines.index("```", lines.index("flowchart LR"))] == [
        '  T99["✅ 99 base<br/>integrated"]',
        '  T5["✅ 5 done<br/>integrated"]', '  T6["➖ 6 old<br/>superseded"]',
        '  T7["🔄 7 new #quot;x#quot;<br/>reviewing"]', '  T8["⏳ 8 wait<br/>ready"]',
        '  T5 -->|"api.py #quot;load#quot; #124; #lt;T#gt; #91;v2#93; #35;1 #96;x#96;"| T7',
        "  T99 --> T7",
    ]
    assert _progress(records, []) == []


def test_dependencies_row_and_progress_edges_name_recorded_artifacts(project: Path, remote: Path) -> None:
    """Recorded artifacts follow their dependency; Tasks stored without them back up as before."""
    from test_task_graph import _strip_dependency_artifacts

    _register_summary()
    _operate("task_register", _task(task_id="4", task_name="third", title="Third", parent_id="1",
                                    dependencies=["2", "3"], dependency_artifacts={
                                        "2": 'first.py "load" | <T> [v2]', "3": "second.md report"}))
    numbers = {task_id: _backup_task(task_id)["backup"]["issue"]["number"] for task_id in "14"}
    summary, third = _issues(remote)[numbers["1"]]["body"], _issues(remote)[numbers["4"]]["body"]
    assert '| Dependencies | `2` (first.py "load" \\| <T> [v2]), `3` (second.md report) |' in third
    assert '  T2 -->|"first.py #quot;load#quot; #124; #lt;T#gt; #91;v2#93;"| T4' in summary
    assert '  T3 -->|"second.md report"| T4' in summary

    # Task 4 kept one artifact when stored; the others recorded none.
    _strip_dependency_artifacts(Path(".graphtraj/state").resolve(), {"4": {"3": "second.md report"}})
    assert [_backup_task(task_id)["outcome"] for task_id in "14"] == ["updated", "updated"]
    summary, third = _issues(remote)[numbers["1"]]["body"], _issues(remote)[numbers["4"]]["body"]
    assert "| Dependencies | `2`, `3` (second.md report) |" in third
    assert "  T2 --> T3" in summary and "  T2 --> T4" in summary
    assert '  T3 -->|"second.md report"| T4' in summary
    assert "| Dependencies | `42` |" in _issues(remote)[numbers["1"]]["body"]


_BUDGETED_BODY = (
    "---\n"
    "difficulty: medium | wide\n"
    "difficulty_reason: Spans two modules\n"
    "execution_budget:\n"
    "  estimated_minutes:\n"
    "    implementation: 50\n"
    "    total: 80\n"
    "  planned_sessions:\n"
    "    team_leader: 1\n"
    "    engineer: 1\n"
    "  correction_rounds: 2\n"
    "  estimation_note: Includes review\n"
    "  on_exceed: Report to the parent\n"
    "---\n"
    "# `Backup` this task\n"
    "\n"
    "Deliver the backup.\n"
)


def _rendered(body: str, **facts: Any) -> str:
    """Render local Task 42 with ``body`` and the given state facts."""
    task = {**_task(body=body), "status": "implementing", "active": True, **facts}
    return _render(task, "abc", {"42": {"children": []}})["body"]


def test_budget_renders_as_table_rows_and_a_collapsed_card_without_raw_front_matter() -> None:
    """No ``---`` line follows text, so GitHub and GitLab show no Setext heading."""
    body  = _rendered(_BUDGETED_BODY, replaced_by=["43"])
    lines = body.splitlines()
    assert lines[0] == "<!-- graphtraj-task-backup task=42 marker=abc -->"
    assert lines[1] == ("> **GraphTraj Task `42`** (`backup-this-task`) · Local Task is "
                        "authoritative; remote edits are not imported.")
    assert lines[3:12] == [
        "| Field | Value |", "| --- | --- |",
        "| Status | 🔄 `implementing` |", "| Disposition | `active` |", "| Parent | none |",
        "| Dependencies | none |", "| Difficulty | medium \\| wide |",
        "| Budget | `80 min` · `2` correction rounds |", "| Replaced by | `43` |",
    ]
    assert "<details>\n<summary>Difficulty & Execution Budget Details</summary>\n\n" in body
    assert "<details open" not in body
    for row in ("| Difficulty reason | Spans two modules |",
                "| Estimated minutes | total `80` · implementation `50` |",
                "| Planned sessions | `team_leader` × 1 · `engineer` × 1 |",
                "| Correction rounds | 2 |", "| Estimation note | Includes review |",
                "| On exceed | Report to the parent |"):
        assert row in lines
    assert "Revision reason" not in body
    assert "execution_budget:" not in body and "difficulty_reason:" not in body
    # The repeated title heading is dropped; the rule is isolated by blank lines.
    assert body.endswith("</details>\n\n---\n\nDeliver the backup.\n")
    for index, line in enumerate(lines):
        if line == "---":
            assert lines[index - 1] == "" and lines[index + 1] == ""


def test_unbudgeted_body_has_no_card_and_keeps_other_headings() -> None:
    """Only a heading equal to the title is dropped."""
    plain = _rendered("# Another heading\n\nDeliver the backup.\n")
    assert "<details>" not in plain and "| Difficulty |" not in plain
    assert plain.endswith("| Dependencies | none |\n\n---\n\n# Another heading\n\nDeliver the backup.\n")


def test_an_issue_published_in_the_former_layout_is_updated_without_conflict(
    project: Path, remote: Path,
) -> None:
    """The mapping's published copy, not the layout, decides whether the remote was edited."""
    _backup("--repository", "owner/repo")
    mapping_path = project / ".graphtraj/state/task-backups.yml"
    stored       = yaml.safe_load(mapping_path.read_text())
    former       = "\n".join([
        "<!-- graphtraj-task-backup task=42 marker={0} -->".format(stored["backups"][0]["marker"]),
        "Backup of local GraphTraj Task 42 (`backup-this-task`). The local Task is "
        "authoritative; remote edits are not imported.",
        "", "- Status: pending", "- Disposition: active", "- Parent: none",
        "- Dependencies: none", "- Replaced by: none", "", "---", "", "Deliver the backup.\n",
    ])
    stored["backups"][0]["published"]["body"] = former
    mapping_path.write_text(yaml.safe_dump(stored, sort_keys=False))
    document = json.loads(remote.read_text())
    next(issue for issue in document["issues"] if issue["number"] == 43)["body"] = former
    remote.write_text(json.dumps(document))

    code, updated = _backup("--repository", "owner/repo")

    assert (code, updated["outcome"]) == (0, "updated")
    assert "| Status | ⏳ `pending` |" in _issues(remote)[43]["body"]
    assert "- Status:" not in _issues(remote)[43]["body"]
