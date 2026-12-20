"""Editable revision JSON export and partial-field task_revise patch support."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from conftest import current_definition
from graftling.schema import SUPPORTED, schema_errors
from graphtraj.execution.execution_budget import (
    read_execution_budget, split_execution_budget_front_matter,
)
from graphtraj.graph import task_protocol as protocol
from graphtraj.graph.task_graph import (
    complete_task,
    export_revision_document,
    read_graph,
    register_task,
    revise_tasks,
    revision_errors,
)
from graphtraj.interfaces import gateway
from test_task_graph import FIXTURE_BUDGET, _configure, _task


_DETAILED_BUDGET = (
    "---\n"
    "difficulty: medium\n"
    "difficulty_reason: Detailed test task budget.\n"
    "execution_budget:\n"
    "  estimated_minutes:\n"
    "    implementation: 40\n"
    "    review_and_validation: 20\n"
    "    total: 60\n"
    "  planned_sessions:\n"
    "    engineer: 1\n"
    "  correction_rounds: 2\n"
    "  estimation_note: Initial estimate.\n"
    "  on_exceed: Report progress before extending.\n"
    "---\n"
)


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """Configure a project with a Summary parent (1) and two child Tasks (2 -> 3)."""
    state = _configure(tmp_path)
    (tmp_path / "evidence.md").write_text("Verified task graph evidence.\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    register_task(state, tmp_path, _task("1", "stage-summary", budget=False))
    register_task(state, tmp_path, {
        **_task("2", "first-step", budget=False),
        "parent_id": "1",
        "body":      _DETAILED_BUDGET + "# First Step\n\nExact markdown line 1.\n\n- bullet `code`\n",
    })
    register_task(state, tmp_path, {
        **_task("3", "second-step", dependencies=["2"], budget=False),
        "parent_id":            "1",
        "dependency_artifacts": {"2": "first_step.py API"},
        "body":                 "Consume first step.\n",
    })
    return tmp_path, state


def _call_revise(arguments: dict[str, Any], *, success: bool = True) -> dict[str, Any]:
    """Execute ``task_revise`` through the public gateway."""
    result = gateway.handle_request({
        "action":    "execute",
        "feature":   "task_revise",
        "arguments": arguments,
    })
    assert result.failed is not success, result.document
    return result.document


def _schema_keywords(schema: Any) -> set[str]:
    """Collect every JSON Schema keyword used anywhere in ``schema``."""
    if not isinstance(schema, dict):
        return set()
    keywords = set(schema)
    for key, value in schema.items():
        if key == "properties" and isinstance(value, dict):
            for prop in value.values():
                keywords |= _schema_keywords(prop)
        elif key in {"items", "additionalProperties"} and isinstance(value, dict):
            keywords |= _schema_keywords(value)
        elif key == "anyOf" and isinstance(value, list):
            for alt in value:
                keywords |= _schema_keywords(alt)
    return keywords


def test_revision_schemas_use_only_supported_graftling_keywords() -> None:
    """REVISION_TASK_SCHEMA and REVISION_SCHEMA stay strictly inside graftling's vocabulary."""
    assert _schema_keywords(protocol.REVISION_TASK_SCHEMA) <= SUPPORTED
    assert _schema_keywords(protocol.REVISION_SCHEMA) <= SUPPORTED
    assert protocol.definition_schema(revision=True) is protocol.REVISION_TASK_SCHEMA
    assert protocol.REVISION_TASK_SCHEMA["required"] == ["current_definition", "task_id"]
    assert schema_errors(
        {
            "product_preserving":  True,
            "caused_by_event_ids": [],
            "evidence_refs":       ["evidence.md"],
            "tasks":               [{"task_id": "2", "current_definition": "definitions/e.md"}],
        },
        protocol.REVISION_SCHEMA,
        "arguments",
    ) == []


def test_export_revision_json_roundtrip_with_local_replace_and_arguments_file(
    project: tuple[Path, Path],
) -> None:
    """read_graph(..., export_file=...) writes clean REVISION_SCHEMA JSON usable directly after .replace()."""
    root, state = project

    # Export via details (precedence over task_id) into a nested workspace directory.
    graph = read_graph(
        state,
        view="full",
        task_id="1",
        details=["3", "2", "3"],
        harness_root=root,
        export_file="tmp/edits/rev.json",
    )
    exported_path = Path(graph["exported_file"])
    assert exported_path == (root / "tmp/edits/rev.json").resolve()
    assert exported_path.is_file()

    raw_text = exported_path.read_text(encoding="utf-8")
    assert raw_text.endswith("\n")
    exported = json.loads(raw_text)

    assert exported["product_preserving"] is True
    assert len(exported["caused_by_event_ids"]) == 1
    assert exported["reopen_task_ids"] == []
    assert exported["evidence_refs"] == [
        ".graphtraj/state/tasks/3-second-step/" + current_definition(state, "3"),
        ".graphtraj/state/tasks/2-first-step/" + current_definition(state, "2"),
    ]
    assert [item["task_id"] for item in exported["tasks"]] == ["3", "2"]

    expected_keys = set(protocol.TASK_PROPERTIES) | {"current_definition"}
    runtime_keys  = {
        "status", "active", "worktree", "branch", "active_team_ordinal",
        "current_candidate", "children", "progress", "delivery", "ready", "outcome",
    }
    for item in exported["tasks"]:
        assert set(item) == expected_keys
        assert runtime_keys.isdisjoint(item)

    # Local text .replace() edit on exported JSON -> direct task_revise via arguments_file.
    edited = raw_text.replace("Consume first step.", "Consume first step with updated checks.")
    exported_path.write_text(edited, encoding="utf-8")

    request = gateway.read_arguments_file(
        {"action": "execute", "feature": "task_revise", "arguments_file": "tmp/edits/rev.json"},
        root,
    )
    result = gateway.handle_request(request, cwd=root)
    assert not result.failed, result.document

    after = read_graph(state, view="full", details=["3"])["details"]["3"]
    assert after["body"] == "Consume first step with updated checks.\n"

    # Exporting via task_id alone (when details is empty) works and picks latest revised event.
    single_graph = read_graph(
        state,
        view="current",
        task_id="3",
        harness_root=root,
        export_file="tmp/single.json",
    )
    single_doc = json.loads(Path(single_graph["exported_file"]).read_text(encoding="utf-8"))
    assert [item["task_id"] for item in single_doc["tasks"]] == ["3"]
    assert single_doc["caused_by_event_ids"] == [result.document["event_id"]]

    # Integrated tasks still export with reopen_task_ids: [] (never auto-reopened).
    register_task(state, root, {
        **_task("4", "done-leaf", dependencies=["3"], budget=False),
        "parent_id":            "1",
        "dependency_artifacts": {"3": "second_step output"},
    })
    complete_task(state, root, {
        "task_id":             "2",
        "current_definition":  current_definition(state, "2"),
        "reason":              "Completed task 2.",
        "cancelled_scope":     {},
        "caused_by_event_ids": [],
        "evidence_refs":       ["evidence.md"],
    })
    done_path = export_revision_document(state, root, ["2"], "tmp/done.json")
    done_doc  = json.loads(done_path.read_text(encoding="utf-8"))
    assert done_doc["reopen_task_ids"] == []
    assert done_doc["tasks"][0]["task_id"] == "2"


def test_export_revision_path_boundary_and_argument_errors(
    project: tuple[Path, Path],
    tmp_path: Path,
) -> None:
    """Reject missing targets, out-of-workspace paths, .graphtraj paths, directories and symlinks."""
    root, state = project

    with pytest.raises(ValueError, match="requires harness_root"):
        read_graph(state, task_id="2", export_file="tmp/out.json")

    with pytest.raises(ValueError, match="requires task_id or non-empty details"):
        read_graph(state, harness_root=root, export_file="tmp/out.json")

    with pytest.raises(ValueError, match="at least one task_id"):
        export_revision_document(state, root, [], "tmp/out.json")

    with pytest.raises(ValueError, match="Task 99 is not registered"):
        read_graph(state, details=["99"], harness_root=root, export_file="tmp/unregistered.json")
    assert not (root / "tmp/unregistered.json").exists()

    outside = tmp_path.parent / "outside-export.json"
    (root / "existing-dir").mkdir()
    (root / "real-file.json").write_text("{}", encoding="utf-8")
    (root / "link-file.json").symlink_to(root / "real-file.json")
    (root / "broken-link.json").symlink_to(root / "does-not-exist.json")
    (root / "escape-dir").symlink_to(tmp_path.parent)
    (root / "private-link").symlink_to(root / ".graphtraj")

    invalid_paths: list[str | Path] = [
        "",
        "   ",
        ".",
        root,
        "../outside-export.json",
        outside,
        ".graphtraj/rev.json",
        "sub/../.graphtraj/rev.json",
        "existing-dir",
        "link-file.json",
        "broken-link.json",
        "escape-dir/out.json",
        "private-link/out.json",
    ]
    for bad_path in invalid_paths:
        with pytest.raises(ValueError):
            export_revision_document(state, root, ["2"], bad_path)

    # Absolute path inside harness_root works cleanly (even when tmp_path lives under a symlinked /tmp).
    abs_target = root / "tmp/abs-export.json"
    written    = export_revision_document(state, root, ["2"], abs_target)
    assert written == abs_target.resolve()
    assert written.is_file()


def test_partial_revise_title_cancel_and_dependency_artifact_merge(
    project: tuple[Path, Path],
) -> None:
    """Existing Tasks accept minimal field patches while preserving omitted fields and artifact rules."""
    root, state = project
    register_task(state, root, {
        **_task("4", "extra-input", dependencies=["2"], budget=False),
        "parent_id":            "1",
        "dependency_artifacts": {"2": "first_step.py API"},
    })
    register_task(state, root, {
        **_task("5", "sink-task", dependencies=["3", "4"], budget=False),
        "parent_id":            "1",
        "dependency_artifacts": {"3": "second_step output", "4": "extra_input schema"},
    })

    # 1. Title-only patch preserves body, dependencies, parent_id and artifacts.
    before_3 = read_graph(state, view="full", details=["3"])["details"]["3"]
    _call_revise({
        "product_preserving":  True,
        "caused_by_event_ids": [],
        "evidence_refs":       ["evidence.md"],
        "tasks":               [{
            "task_id":            "3",
            "current_definition": before_3["current_definition"],
            "title":              "Updated Second Step Title",
        }],
    })
    after_3 = read_graph(state, view="full", details=["3"])["details"]["3"]
    assert after_3["title"] == "Updated Second Step Title"
    assert after_3["body"] == before_3["body"]
    assert after_3["dependencies"] == ["2"]
    assert after_3["dependency_artifacts"] == {"2": "first_step.py API"}
    assert after_3["parent_id"] == "1"

    # 2. Removing a dependency without resending dependency_artifacts drops the removed edge cleanly.
    _call_revise({
        "product_preserving":  True,
        "caused_by_event_ids": [],
        "evidence_refs":       ["evidence.md"],
        "tasks":               [{
            "task_id":            "5",
            "current_definition": current_definition(state, "5"),
            "dependencies":       ["3"],
        }],
    })
    after_5 = read_graph(state, view="full", details=["5"])["details"]["5"]
    assert after_5["dependencies"] == ["3"]
    assert after_5["dependency_artifacts"] == {"3": "second_step output"}

    # 3. Adding a dependency while supplying ONLY the new edge's artifact retains existing entries.
    _call_revise({
        "product_preserving":  True,
        "caused_by_event_ids": [],
        "evidence_refs":       ["evidence.md"],
        "tasks":               [{
            "task_id":              "5",
            "current_definition":   current_definition(state, "5"),
            "dependencies":         ["3", "4"],
            "dependency_artifacts": {"4": "extra_input v2 schema"},
        }],
    })
    after_5_added = read_graph(state, view="full", details=["5"])["details"]["5"]
    assert after_5_added["dependencies"] == ["3", "4"]
    assert after_5_added["dependency_artifacts"] == {
        "3": "second_step output",
        "4": "extra_input v2 schema",
    }

    # 4. Adding a dependency while omitting its artifact fails dependency_artifact_errors.
    with pytest.raises(ValueError, match="dependency_artifacts.4 is missing"):
        revise_tasks(state, root, {
            "product_preserving":  True,
            "caused_by_event_ids": [],
            "evidence_refs":       ["evidence.md"],
            "tasks":               [{
                "task_id":            "3",
                "current_definition": current_definition(state, "3"),
                "dependencies":       ["2", "4"],
            }],
        })

    # 5. Updating dependency_artifacts alone validates against inherited dependencies.
    _call_revise({
        "product_preserving":  True,
        "caused_by_event_ids": [],
        "evidence_refs":       ["evidence.md"],
        "tasks":               [{
            "task_id":              "3",
            "current_definition":   current_definition(state, "3"),
            "dependency_artifacts": {"2": "first_step.py refined API"},
        }],
    })
    assert read_graph(state, view="full", details=["3"])["details"]["3"]["dependency_artifacts"] == {
        "2": "first_step.py refined API",
    }

    with pytest.raises(ValueError, match="dependency_artifacts.4 is not a dependency"):
        revise_tasks(state, root, {
            "product_preserving":  True,
            "caused_by_event_ids": [],
            "evidence_refs":       ["evidence.md"],
            "tasks":               [{
                "task_id":              "3",
                "current_definition":   current_definition(state, "3"),
                "dependency_artifacts": {"2": "first_step.py refined API", "4": "extra_input schema"},
            }],
        })

    # 6. Cancelling an existing task requires only task_id, current_definition, disposition and reason.
    _call_revise({
        "product_preserving":  True,
        "caused_by_event_ids": [],
        "evidence_refs":       ["evidence.md"],
        "tasks":               [{
            "task_id":            "4",
            "current_definition": current_definition(state, "4"),
            "disposition":        "cancelled",
            "retirement_reason":  "Superseded by consolidated pipeline in Task 3.",
        }],
    })
    cancelled_4 = read_graph(state, view="full", details=["4"])["details"]["4"]
    assert cancelled_4["disposition"] == "cancelled"
    assert cancelled_4["active"] is False
    assert cancelled_4["retirement_reason"] == "Superseded by consolidated pipeline in Task 3."


def test_execution_budget_patch_increments_total_and_preserves_markdown_bytes(
    project: tuple[Path, Path],
) -> None:
    """execution_budget_patch updates total and revision_reason while keeping Markdown prose byte-identical."""
    root, state = project
    before_body = read_graph(state, view="full", details=["2"])["details"]["2"]["body"]
    before_tail = split_execution_budget_front_matter(before_body)[2]

    _call_revise({
        "product_preserving":  True,
        "caused_by_event_ids": [],
        "evidence_refs":       ["evidence.md"],
        "tasks":               [{
            "task_id":                "2",
            "current_definition":     current_definition(state, "2"),
            "execution_budget_patch": {
                "additional_minutes": 25,
                "revision_reason":    "Observed benchmark progress; 25 min needed for final pass.",
            },
        }],
    })
    after_body   = read_graph(state, view="full", details=["2"])["details"]["2"]["body"]
    after_tail   = split_execution_budget_front_matter(after_body)[2]
    after_budget = read_execution_budget(after_body)

    assert after_tail == before_tail
    assert after_budget is not None
    assert after_budget.definition["execution_budget"]["estimated_minutes"] == {
        "implementation":        40,
        "review_and_validation": 20,
        "total":                 85,
    }
    assert after_budget.revision_reason == "Observed benchmark progress; 25 min needed for final pass."

    # Fractional increment preserves fractional total cleanly.
    _call_revise({
        "product_preserving":  True,
        "caused_by_event_ids": [],
        "evidence_refs":       ["evidence.md"],
        "tasks":               [{
            "task_id":                "2",
            "current_definition":     current_definition(state, "2"),
            "execution_budget_patch": {
                "additional_minutes": 12.5,
                "revision_reason":    "Additional 12.5 min for verification.",
            },
        }],
    })
    frac_body   = read_graph(state, view="full", details=["2"])["details"]["2"]["body"]
    frac_budget = read_execution_budget(frac_body)
    assert frac_budget is not None
    assert frac_budget.definition["execution_budget"]["estimated_minutes"]["total"] == 97.5
    assert split_execution_budget_front_matter(frac_body)[2] == before_tail

    # Combining execution_budget_patch with body is refused statelessly.
    combined = _call_revise({
        "product_preserving":  True,
        "caused_by_event_ids": [],
        "evidence_refs":       ["evidence.md"],
        "tasks":               [{
            "task_id":                "2",
            "current_definition":     current_definition(state, "2"),
            "body":                   frac_body,
            "execution_budget_patch": {
                "additional_minutes": 10,
                "revision_reason":    "Duplicate edit attempt.",
            },
        }],
    }, success=False)
    assert any(
        item["path"] == "arguments.tasks[0].execution_budget_patch"
        and "cannot be combined with body" in item["reason"]
        for item in combined["error"]["errors"]
    )

    # Patching an unbudgeted task fails cleanly.
    with pytest.raises(ValueError, match="has no execution_budget to patch"):
        revise_tasks(state, root, {
            "product_preserving":  True,
            "caused_by_event_ids": [],
            "evidence_refs":       ["evidence.md"],
            "tasks":               [{
                "task_id":                "3",
                "current_definition":     current_definition(state, "3"),
                "execution_budget_patch": {
                    "additional_minutes": 15,
                    "revision_reason":    "No budget exists on task 3.",
                },
            }],
        })

    # Invalid patch values (zero, negative, NaN, bool, blank reason) are rejected.
    for bad_minutes in (0, -5, math.nan, math.inf, True):
        bad = _call_revise({
            "product_preserving":  True,
            "caused_by_event_ids": [],
            "evidence_refs":       ["evidence.md"],
            "tasks":               [{
                "task_id":                "2",
                "current_definition":     current_definition(state, "2"),
                "execution_budget_patch": {
                    "additional_minutes": bad_minutes,
                    "revision_reason":    "Valid reason text.",
                },
            }],
        }, success=False)
        assert any(
            item["path"] == "arguments.tasks[0].execution_budget_patch.additional_minutes"
            for item in bad["error"]["errors"]
        )

    blank_reason = _call_revise({
        "product_preserving":  True,
        "caused_by_event_ids": [],
        "evidence_refs":       ["evidence.md"],
        "tasks":               [{
            "task_id":                "2",
            "current_definition":     current_definition(state, "2"),
            "execution_budget_patch": {
                "additional_minutes": 10,
                "revision_reason":    "   ",
            },
        }],
    }, success=False)
    assert any(
        item["path"] == "arguments.tasks[0].execution_budget_patch.revision_reason"
        for item in blank_reason["error"]["errors"]
    )


def test_partial_revise_enforces_optimistic_lock_new_task_completeness_and_graph_invariants(
    project: tuple[Path, Path],
) -> None:
    """Stale locks, incomplete new tasks, unknown targets and graph invariant violations stay refused."""
    root, state = project

    # 1. Stale current_definition is rejected.
    stale_def = current_definition(state, "3")
    _call_revise({
        "product_preserving":  True,
        "caused_by_event_ids": [],
        "evidence_refs":       ["evidence.md"],
        "tasks":               [{
            "task_id":            "3",
            "current_definition": stale_def,
            "title":              "First Update",
        }],
    })
    with pytest.raises(ValueError, match="current_definition changed"):
        revise_tasks(state, root, {
            "product_preserving":  True,
            "caused_by_event_ids": [],
            "evidence_refs":       ["evidence.md"],
            "tasks":               [{
                "task_id":            "3",
                "current_definition": stale_def,
                "title":              "Stale Second Update",
            }],
        })

    # 2. Blank current_definition is rejected by stateless revision_errors.
    blank_errors = revision_errors(
        {
            "product_preserving":  True,
            "caused_by_event_ids": [],
            "evidence_refs":       ["evidence.md"],
            "tasks":               [{"task_id": "3", "current_definition": "   ", "title": "X"}],
        },
        "arguments",
    )
    assert any(item["path"] == "arguments.tasks[0].current_definition" for item in blank_errors)

    # 3. Unknown task with non-null current_definition is rejected.
    with pytest.raises(ValueError, match="Unknown Task 99 cannot specify a non-null current_definition"):
        revise_tasks(state, root, {
            "product_preserving":  True,
            "caused_by_event_ids": [],
            "evidence_refs":       ["evidence.md"],
            "tasks":               [{
                "task_id":            "99",
                "current_definition": "definitions/20261221T000000.000000+0900.md",
                "title":              "Ghost",
            }],
        })

    # 4. New task (current_definition: None) requires all 12 TASK_PROPERTIES and forbids execution_budget_patch.
    incomplete_new = _call_revise({
        "product_preserving":  True,
        "caused_by_event_ids": [],
        "evidence_refs":       ["evidence.md"],
        "tasks":               [{
            "task_id":                "9",
            "current_definition":     None,
            "title":                  "Incomplete New Task",
            "execution_budget_patch": {"additional_minutes": 10, "revision_reason": "Nope"},
        }],
    }, success=False)
    err_paths = {item["path"] for item in incomplete_new["error"]["errors"]}
    assert "arguments.tasks[0].body" in err_paths
    assert "arguments.tasks[0].task_name" in err_paths
    assert "arguments.tasks[0].execution_budget_patch" in err_paths

    # 5. Cycle introduction via partial dependencies patch is rejected.
    with pytest.raises(ValueError, match="DAG"):
        revise_tasks(state, root, {
            "product_preserving":  True,
            "caused_by_event_ids": [],
            "evidence_refs":       ["evidence.md"],
            "tasks":               [{
                "task_id":              "2",
                "current_definition":   current_definition(state, "2"),
                "dependencies":         ["3"],
                "dependency_artifacts": {"3": "cyclic output"},
            }],
        })

    # 6. Disconnecting / removing all upstream dependencies via partial patch is rejected.
    with pytest.raises(ValueError, match="no upstream dependencies"):
        revise_tasks(state, root, {
            "product_preserving":  True,
            "caused_by_event_ids": [],
            "evidence_refs":       ["evidence.md"],
            "tasks":               [{
                "task_id":            "3",
                "current_definition": current_definition(state, "3"),
                "dependencies":       [],
            }],
        })

    # 7. Attaching a child to a budgeted task via partial parent_id patch is rejected.
    register_task(state, root, {
        **_task("6", "budgeted-sibling", dependencies=["2"], budget=False),
        "parent_id":            "1",
        "dependency_artifacts": {"2": "first_step.py API"},
        "body":                 FIXTURE_BUDGET + "Independent budgeted sibling.\n",
    })
    with pytest.raises(ValueError, match="must not carry an execution_budget"):
        revise_tasks(state, root, {
            "product_preserving":  True,
            "caused_by_event_ids": [],
            "evidence_refs":       ["evidence.md"],
            "tasks":               [{
                "task_id":            "3",
                "current_definition": current_definition(state, "3"),
                "parent_id":          "6",
            }],
        })

    # 8. Cancelling an active task without retirement_reason is rejected after merge.
    with pytest.raises(ValueError, match="disposition or retirement facts are invalid"):
        revise_tasks(state, root, {
            "product_preserving":  True,
            "caused_by_event_ids": [],
            "evidence_refs":       ["evidence.md"],
            "tasks":               [{
                "task_id":            "3",
                "current_definition": current_definition(state, "3"),
                "disposition":        "cancelled",
            }],
        })

    # 9. Changing task_name is rejected.
    with pytest.raises(ValueError, match="stable Task identity cannot change"):
        revise_tasks(state, root, {
            "product_preserving":  True,
            "caused_by_event_ids": [],
            "evidence_refs":       ["evidence.md"],
            "tasks":               [{
                "task_id":            "3",
                "current_definition": current_definition(state, "3"),
                "task_name":          "renamed-step",
            }],
        })

    # 10. No-op partial patch is rejected.
    with pytest.raises(ValueError, match="does not introduce a new durable fact"):
        revise_tasks(state, root, {
            "product_preserving":  True,
            "caused_by_event_ids": [],
            "evidence_refs":       ["evidence.md"],
            "tasks":               [{
                "task_id":            "3",
                "current_definition": current_definition(state, "3"),
            }],
        })

    # 11. Revising completed task scope without reopen_task_ids fails; minimal reopen patch succeeds.
    complete_task(state, root, {
        "task_id":             "2",
        "current_definition":  current_definition(state, "2"),
        "reason":              "Accepted task 2.",
        "cancelled_scope":     {},
        "caused_by_event_ids": [],
        "evidence_refs":       ["evidence.md"],
    })
    with pytest.raises(ValueError, match="Explicitly reopen completed task 2"):
        revise_tasks(state, root, {
            "product_preserving":  True,
            "caused_by_event_ids": [],
            "evidence_refs":       ["evidence.md"],
            "tasks":               [{
                "task_id":                "2",
                "current_definition":     current_definition(state, "2"),
                "execution_budget_patch": {
                    "additional_minutes": 10,
                    "revision_reason":    "Needs reopen first.",
                },
            }],
        })

    _call_revise({
        "product_preserving":  True,
        "caused_by_event_ids": [],
        "evidence_refs":       ["evidence.md"],
        "reopen_task_ids":     ["2"],
        "tasks":               [{
            "task_id":            "2",
            "current_definition": current_definition(state, "2"),
        }],
    })
    assert read_graph(state, view="full", details=["2"])["details"]["2"]["status"] == "pending"
