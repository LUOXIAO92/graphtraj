"""One-way backup of local Tasks to explicitly mapped GitHub Issues.

The local Task is the only authority. A backup publishes its explicit
definition and state fields to one mapped Issue and never reads remote fields
back into the Task graph. Mappings live in ``<state>/task-backups.yml``::

    task_id:    "42"            # local Task identity (or "__overview__")
    adapter:    github
    host:       github.com      # GitHub service address used by ``gh``
    repository: owner/name
    marker:     <random hex>    # embedded in the Issue body; identifies our creation
    issue:      {number, id, node_id, url} | null
    published:  {title, body, state} | null   # remote copy after our last write
    pending_since: <UTC time a creation was first attempted>
    last_error:   {at, message} | null
    last_published_at: <UTC time> | null
    replaced_issue: {number, url}   # only while recreating a deleted Issue

When GitHub answers that the mapped Issue was deleted (HTTP 410), the mapping
gets a fresh marker, ``issue: null`` and ``replaced_issue`` before a new Issue
is created, so a retry adopts the marked Issue instead of creating another. The
next successful backup reports ``recreated`` with ``replaced_issue`` and drops
that field; Sub-issue relations follow the new Issue as below.

Three-scale DAG rendering keeps long-horizon graphs readable on GitHub:
1. Macro: a standing open ``[GraphTraj] Project Task Graph Overview`` Issue
   (stored under reserved ``task_id: "__overview__"``) folds each top-level
   Summary into one node with child progress and folds older history beyond
   ``MAX_MACRO_NODES`` top-level units into a single ``Earlier History`` node.
2. Meso: any Task with local ``children`` renders its integrated / required
   child counts, a ``flowchart LR`` local summary DAG with clickable ``#N`` /
   ``owner/name#N`` references, nested sub-Summary progress, dependency
   artifact edge labels and a clickable child index table.
3. Micro: any leaf Task with at least one connected 1-hop neighbor renders a
   collapsed ``Local Dependency Subgraph (1-hop)`` highlighting itself.

After publishing, the Issue is attached as a real Sub-issue to its mapped
parent, and its mapped children to it; endpoints are resolved only through
mappings on the same host, in any repository (a Task's mapping in the same
repository is preferred, otherwise its only one on the host), and unmapped ones
are reported as pending. The relation follows the local parent: a Task without
one is detached from a mapped remote parent (``unlinked``) and a child under a
different mapped parent is moved (``moved``); a remote parent that is not
mapped is reported as ``other-parent`` and never changed.

Remote requests use the installed ``gh api`` command, so its existing login or
the standard ``GH_TOKEN`` / ``GITHUB_TOKEN`` variables supply credentials and
this module never handles a token.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import secrets
import shutil
import subprocess
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

from graphtraj import file_lock
from graphtraj.configuration.project_configuration import (
    ProjectConfigurationError,
    configuration_file,
    load_project_configuration,
)
from graphtraj.execution.execution_budget import (
    read_execution_budget,
    split_execution_budget_front_matter,
)
from graphtraj.graph.task_graph import read_graph
from graphtraj.graph.task_protocol import TASK_ID

_REPOSITORY          = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z")
_HOST                = re.compile(r"[A-Za-z0-9.-]+(?::\d+)?\Z")
_FIELDS              = ("title", "body", "state")
_BACKUP_KEYS         = frozenset({"repository", "host", "overview_issue"})
_OVERVIEW_TASK_ID    = "__overview__"
_OVERVIEW_TITLE      = "[GraphTraj] Project Task Graph Overview"
MAX_MACRO_NODES      = 25
_MAX_MACRO_EDGE_LEN  = 72
_POSIX_STANDARD_SYSTEM_BIN_DIRS = ("/opt/homebrew/bin", "/opt/homebrew/sbin", "/usr/local/bin")
_MARKS = {"integrated": "✅", "pending": "⏳", "ready": "⏳", "blocked": "⛔", "escalated": "⛔"}


class RemoteError(Exception):
    """A GitHub request did not complete; local Tasks are unaffected."""


class IssueDeleted(RemoteError):
    """GitHub answered that the mapped Issue was deleted (HTTP 410)."""


def _gh_executable() -> str:
    """Resolve ``gh`` from ``PATH``, falling back to standard POSIX bin directories."""
    found = shutil.which("gh")
    if found is not None or os.name != "posix":
        return found or "gh"

    candidates: list[str] = []
    try:
        candidates.append(str(Path.home() / ".local" / "bin"))
    except RuntimeError:
        pass
    candidates.extend(_POSIX_STANDARD_SYSTEM_BIN_DIRS)
    return shutil.which("gh", path=os.pathsep.join(candidates)) or "gh"


def gh_api(host: str, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
    """Send one REST request through ``gh api`` and return its decoded JSON.

    Raises
    ------
    RemoteError
        When ``gh`` is missing, times out, or reports a failed request.
    """
    command = [_gh_executable(), "api", "--hostname", host, "--method", method, path]
    if payload is not None:
        command += ["--input", "-"]
    try:
        completed = subprocess.run(
            command,
            input          = json.dumps(payload) if payload is not None else None,
            capture_output = True,
            text           = True,
            timeout        = 60,
            check          = False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RemoteError(f"gh api {method} {path} failed: {error}") from error
    if completed.returncode != 0:
        message = (completed.stderr.strip() or completed.stdout.strip())[-500:]
        raise RemoteError(f"gh api {method} {path} failed: {message}")
    return json.loads(completed.stdout)


def resolve_backup_target(
    harness_root: Path,
    repository: str | None = None,
    host: str | None = None,
) -> tuple[str, str, bool]:
    """Resolve the effective backup ``(repository, host, overview_issue)`` target.

    Explicit ``repository`` and ``host`` arguments override values configured
    under ``backup:`` in ``config.yml``. Raises ``ValueError`` if no valid
    repository is available or if either target or the configured ``backup``
    section is invalid.
    """
    configured_repo, configured_host, overview_issue = _read_backup_config(harness_root)
    final_repository = repository if repository is not None else configured_repo
    final_host       = host if host is not None else configured_host

    if not isinstance(final_repository, str) or _REPOSITORY.fullmatch(final_repository) is None:
        raise ValueError(
            "repository must be owner/name (pass repository explicitly or set backup.repository)"
        )
    if not isinstance(final_host, str) or _HOST.fullmatch(final_host) is None:
        raise ValueError("host must be a valid GitHub host name")
    return final_repository, final_host, overview_issue


def _parse_backup_section(backup: Any) -> tuple[str | None, str, bool]:
    """Validate and extract ``(repository, host, overview_issue)`` from raw YAML."""
    if backup is None:
        return None, "github.com", True
    if not isinstance(backup, dict) or not set(backup) <= _BACKUP_KEYS:
        raise ValueError("GraphTraj Config backup must be a mapping of repository, host, overview_issue.")

    configured_repo = backup.get("repository")
    if configured_repo is not None and (
        not isinstance(configured_repo, str) or _REPOSITORY.fullmatch(configured_repo) is None
    ):
        raise ValueError("GraphTraj Config backup.repository must be owner/name or null.")

    configured_host = backup.get("host", "github.com")
    if not isinstance(configured_host, str) or _HOST.fullmatch(configured_host) is None:
        raise ValueError("GraphTraj Config backup.host must be a valid GitHub host name.")

    overview_issue = backup.get("overview_issue", True)
    if not isinstance(overview_issue, bool):
        raise ValueError("GraphTraj Config backup.overview_issue must be a boolean.")
    return configured_repo, configured_host, overview_issue


def _read_backup_config(harness_root: Path) -> tuple[str | None, str, bool]:
    """Read backup settings from ``ProjectConfiguration`` or raw ``config.yml``."""
    try:
        configuration = load_project_configuration(harness_root)
    except ProjectConfigurationError:
        path = configuration_file(harness_root)
        if path.is_symlink() or not path.is_file():
            return None, "github.com", True
        try:
            document = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, yaml.YAMLError) as error:
            raise ValueError("GraphTraj Config is not readable valid YAML.") from error
        if not isinstance(document, dict):
            raise ValueError("GraphTraj Config is invalid.")
        return _parse_backup_section(document.get("backup"))

    if hasattr(configuration, "backup_repository"):
        return (
            configuration.backup_repository,
            getattr(configuration, "backup_host", "github.com"),
            getattr(configuration, "backup_overview_issue", True),
        )
    return None, "github.com", True


def _project_settings_for_state(
    state: Path,
) -> tuple[frozenset[str], tuple[str | None, str, bool]]:
    """Return ``(exempt_tasks, (backup_repo, backup_host, overview_issue))`` for ``state``."""
    resolved = state.resolve()
    for candidate in (resolved, *resolved.parents):
        path = configuration_file(candidate)
        if path.is_symlink() or not path.is_file():
            continue
        try:
            configuration = load_project_configuration(candidate)
        except ProjectConfigurationError:
            try:
                document = yaml.safe_load(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, yaml.YAMLError):
                continue
            if not isinstance(document, dict):
                continue
            paths      = document.get("paths")
            state_path = paths.get("state") if isinstance(paths, dict) else None
            if not isinstance(state_path, str) or (candidate / state_path).resolve() != resolved:
                continue
            task_graph   = document.get("task_graph")
            raw_exempt   = task_graph.get("exempt_tasks", []) if isinstance(task_graph, dict) else []
            exempt_tasks = frozenset(
                item for item in (raw_exempt if isinstance(raw_exempt, list) else [])
                if isinstance(item, str) and TASK_ID.fullmatch(item) is not None
            )
            return exempt_tasks, _parse_backup_section(document.get("backup"))

        if configuration.state.resolve() != resolved:
            continue
        backup = (
            getattr(configuration, "backup_repository", None),
            getattr(configuration, "backup_host", "github.com"),
            getattr(configuration, "backup_overview_issue", True),
        )
        return configuration.exempt_tasks, backup

    return frozenset(), (None, "github.com", True)


def backup_task(
    state: Path,
    task_id: str,
    repository: str,
    host: str = "github.com",
    confirm_remote: str | None = None,
    *,
    cascade: bool = True,
    update_overview: bool | None = None,
) -> tuple[dict[str, Any], bool]:
    """Publish one local Task to its mapped GitHub Issue, creating it once.

    Parameters
    ----------
    state
        The project's Harness State Directory.
    task_id, repository, host
        The local Task and the explicit remote target; together they select
        one mapping.
    confirm_remote
        ``remote_digest`` from a reported conflict. The Agent supplies it after
        reviewing the differences (and revising the local Task if needed) to
        publish over exactly that observed remote copy.
    cascade
        When True, silently refresh already-mapped ancestor Summary Issues (in
        their own mapped repositories) and, after a creation or recreation,
        already-mapped immediate 1-hop neighbors whose ``#N`` links changed.
        A conflict or remote error on a cascade target is recorded and skipped
        without failing the primary backup.
    update_overview
        Controls syncing the standing ``__overview__`` Issue. ``True`` forces
        it, ``False`` skips it, and ``None`` refreshes only when an overview
        mapping already exists for ``(host, repository)`` or when the target
        matches the configured primary ``backup`` repository with
        ``overview_issue`` enabled.

    Returns
    -------
    tuple
        The result document and whether the backup failed. ``outcome`` is
        ``created``, ``recreated``, ``updated``, ``unchanged``, ``conflict``
        or ``failed``; ``recreated`` comes with ``replaced_issue``, the
        deleted Issue's ``{number, url}``.
    """
    if _REPOSITORY.fullmatch(repository) is None or _HOST.fullmatch(host) is None:
        raise ValueError("repository must be owner/name and host a GitHub host name")
    # Unregistered Tasks raise the same ValueError from the graph query.
    graph   = read_graph(state, "full", details=[task_id])
    task    = graph["details"][task_id]
    records = {record["task_id"]: record for record in graph["tasks"]}
    exempt_tasks, (cfg_repo, cfg_host, cfg_overview) = _project_settings_for_state(state)

    descriptor = os.open(str(state / ".task-backups.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    file_lock.flock(descriptor, file_lock.LOCK_EX)
    try:
        backups = _load(state)
        mapping = _find_mapping(backups, task_id, host, repository)
        retry   = mapping is not None
        if mapping is None:
            mapping = _new_mapping(task_id, host, repository)
            backups.append(mapping)

            # Persist the creation intent first so a retry looks for this marker
            # instead of creating a second Issue.
            _save(state, backups)

        def render_desired(marker: str) -> dict[str, str]:
            refs     = _issue_refs(backups, host, repository, records)
            approved = _read_approved_minutes(state, task["task_id"], task["task_name"])
            return _render(task, marker, records, issue_refs=refs, approved_minutes=approved)

        try:
            outcome, conflict = _publish_with_recreate(
                state, backups, mapping, render_desired, retry, confirm_remote,
            )
            # A newly created leaf Issue with a 1-hop subgraph now knows its own #N;
            # publish that final self-reference once so a repeat backup is unchanged.
            if conflict is None and outcome == "created":
                refreshed = render_desired(mapping["marker"])
                if refreshed != mapping["published"]:
                    _, conflict = _publish(mapping, refreshed, False, None)
            hierarchy = [] if conflict is not None else _link(backups, mapping, records)
        except RemoteError as error:
            mapping["last_error"] = {"at": _now(), "message": str(error)}
            _save(state, backups)
            return {"outcome": "failed", "error": str(error), "backup": mapping}, True

        if conflict is not None:
            mapping["last_error"] = {
                "at":      _now(),
                "message": "remote Issue changed since the last backup",
            }
            _save(state, backups)
            return {"outcome": "conflict", **conflict, "backup": mapping}, True

        mapping.update(last_error=None, last_published_at=_now())

        # A recreation, possibly completed by a retry, is reported once.
        replaced      = mapping.pop("replaced_issue", None)
        final_outcome = "recreated" if replaced is not None else outcome
        _save(state, backups)

        cascaded = (
            _cascade_refresh(
                state,
                backups,
                records,
                mapping,
                task_id,
                created_or_recreated=final_outcome in ("created", "recreated"),
            )
            if cascade
            else []
        )

        if update_overview is None:
            has_overview         = _find_mapping(backups, _OVERVIEW_TASK_ID, host, repository) is not None
            matches_primary_repo = cfg_overview and cfg_repo == repository and cfg_host == host
            should_sync_overview = has_overview or matches_primary_repo
        else:
            should_sync_overview = update_overview

        overview_result = None
        if should_sync_overview:
            overview_result, _ = _sync_overview(state, backups, records, host, repository, exempt_tasks)

        result: dict[str, Any] = {
            "outcome":   final_outcome,
            "hierarchy": hierarchy,
            "backup":    mapping,
        }
        if replaced is not None:
            result["replaced_issue"] = replaced
        if cascaded:
            result["cascaded"] = cascaded
        if overview_result is not None:
            result["overview"] = overview_result
        return result, False
    finally:
        file_lock.flock(descriptor, file_lock.LOCK_UN)
        os.close(descriptor)


def backup_tasks(
    state: Path,
    repository: str,
    host: str = "github.com",
    *,
    task_ids: list[str] | None = None,
    include_overview: bool = True,
) -> tuple[dict[str, Any], bool]:
    """Synchronize local Tasks in two passes and optionally refresh the overview.

    Parameters
    ----------
    state
        The project's Harness State Directory.
    repository, host
        Target GitHub repository (``owner/name``) and host.
    task_ids
        Optional explicit list of Task IDs to synchronize. When omitted, every
        local Task is selected except those already uniquely mapped to another
        repository on ``host`` (preserving dual-repository isolation).
    include_overview
        When True, create or refresh the standing ``__overview__`` Issue in
        ``(host, repository)`` after Pass 2.

    Returns
    -------
    tuple
        ``(document, failed)`` where ``document`` summarizes per-outcome counts,
        per-task results and the optional ``overview`` result. ``failed`` is
        True when any selected Task or the overview hit ``conflict`` or
        ``failed``.
    """
    if _REPOSITORY.fullmatch(repository) is None or _HOST.fullmatch(host) is None:
        raise ValueError("repository must be owner/name and host a GitHub host name")

    base_graph   = read_graph(state, "full")
    ordered_all  = sorted((record["task_id"] for record in base_graph["tasks"]), key=int)
    known_ids    = set(ordered_all)
    exempt_tasks, _ = _project_settings_for_state(state)

    if task_ids is not None:
        for tid in task_ids:
            if tid not in known_ids:
                raise ValueError("Task {0} is not registered".format(tid))
        explicit_ids = list(dict.fromkeys(task_ids))
    else:
        explicit_ids = None

    descriptor = os.open(str(state / ".task-backups.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    file_lock.flock(descriptor, file_lock.LOCK_EX)
    try:
        backups = _load(state)
        if explicit_ids is not None:
            selected = explicit_ids
        else:
            selected = []
            for tid in ordered_all:
                same_repo = _find_mapping(backups, tid, host, repository) is not None
                other_repos = [
                    item for item in backups
                    if item["task_id"] == tid and item["host"] == host and item["repository"] != repository
                ]
                # Keep dual-repo Tasks mapped exclusively elsewhere out of this batch.
                if not same_repo and len(other_repos) == 1:
                    continue
                selected.append(tid)

        graph   = read_graph(state, "full", details=selected) if selected else base_graph
        details = graph.get("details", {})
        records = {record["task_id"]: record for record in graph["tasks"]}

        pass1_created:   set[str]                    = set()
        pass1_recreated: dict[str, dict[str, Any]]   = {}
        pass1_terminal:  dict[str, dict[str, Any]]   = {}
        mappings:        dict[str, dict[str, Any]]   = {}

        # Pass 1: assign #N to every unmapped Task before rendering final cross-links.
        for tid in selected:
            mapping = _find_mapping(backups, tid, host, repository)
            if mapping is not None and mapping["issue"] is not None:
                mappings[tid] = mapping
                continue

            retry = mapping is not None
            if mapping is None:
                mapping = _new_mapping(tid, host, repository)
                backups.append(mapping)
                _save(state, backups)
            mappings[tid] = mapping

            def render_pass1(marker: str, current_tid: str = tid) -> dict[str, str]:
                refs     = _issue_refs(backups, host, repository, records)
                current  = details[current_tid]
                approved = _read_approved_minutes(state, current["task_id"], current["task_name"])
                return _render(current, marker, records, issue_refs=refs, approved_minutes=approved)

            try:
                _, conflict = _publish_with_recreate(
                    state, backups, mapping, render_pass1, retry, None,
                )
            except RemoteError as error:
                mapping["last_error"] = {"at": _now(), "message": str(error)}
                _save(state, backups)
                pass1_terminal[tid] = {
                    "task_id": tid, "outcome": "failed", "error": str(error), "backup": mapping,
                }
                continue

            if conflict is not None:
                mapping["last_error"] = {
                    "at":      _now(),
                    "message": "remote Issue changed since the last backup",
                }
                _save(state, backups)
                pass1_terminal[tid] = {
                    "task_id": tid, "outcome": "conflict", **conflict, "backup": mapping,
                }
                continue

            mapping.update(last_error=None, last_published_at=_now())
            replaced = mapping.pop("replaced_issue", None)
            if replaced is not None:
                pass1_recreated[tid] = replaced
            else:
                pass1_created.add(tid)
            _save(state, backups)

        # Pass 2: refresh bodies with complete bidirectional #N links and sync Sub-issues.
        results:          list[dict[str, Any]] = []
        pass2_recreated:  set[str]             = set()
        pass2_succeeded:  list[str]            = []

        for tid in selected:
            if tid in pass1_terminal:
                results.append(pass1_terminal[tid])
                continue

            mapping = mappings[tid]

            def render_pass2(marker: str, current_tid: str = tid) -> dict[str, str]:
                refs     = _issue_refs(backups, host, repository, records)
                current  = details[current_tid]
                approved = _read_approved_minutes(state, current["task_id"], current["task_name"])
                return _render(current, marker, records, issue_refs=refs, approved_minutes=approved)

            try:
                if tid in pass1_created or tid in pass1_recreated:
                    desired = render_pass2(mapping["marker"])
                    if desired == mapping["published"]:
                        outcome, conflict = "unchanged", None
                    else:
                        outcome, conflict = _publish(mapping, desired, False, None)
                else:
                    outcome, conflict = _publish_with_recreate(
                        state, backups, mapping, render_pass2, True, None,
                    )
                hierarchy = [] if conflict is not None else _link(backups, mapping, records)
            except RemoteError as error:
                mapping["last_error"] = {"at": _now(), "message": str(error)}
                _save(state, backups)
                results.append({
                    "task_id": tid, "outcome": "failed", "error": str(error), "backup": mapping,
                })
                continue

            if conflict is not None:
                mapping["last_error"] = {
                    "at":      _now(),
                    "message": "remote Issue changed since the last backup",
                }
                _save(state, backups)
                results.append({
                    "task_id": tid, "outcome": "conflict", **conflict, "backup": mapping,
                })
                continue

            mapping.update(last_error=None, last_published_at=_now())
            replaced = mapping.pop("replaced_issue", None)
            if replaced is not None:
                pass2_recreated.add(tid)
                final_outcome = "recreated"
                replaced_info = replaced
            elif tid in pass1_recreated:
                final_outcome = "recreated"
                replaced_info = pass1_recreated[tid]
            elif tid in pass1_created:
                final_outcome = "created"
                replaced_info = None
            else:
                final_outcome = outcome
                replaced_info = None
            _save(state, backups)
            pass2_succeeded.append(tid)

            entry: dict[str, Any] = {
                "task_id":   tid,
                "outcome":   final_outcome,
                "hierarchy": hierarchy,
                "backup":    mapping,
            }
            if replaced_info is not None:
                entry["replaced_issue"] = replaced_info
            results.append(entry)

        # If an existing Issue was recreated during Pass 2, refresh any succeeded
        # Task in the batch (including recreated leaf self-links) whose #N changed.
        if pass2_recreated:
            refs           = _issue_refs(backups, host, repository, records)
            results_by_tid = {item["task_id"]: item for item in results}
            for tid in pass2_succeeded:
                mapping  = mappings[tid]
                current  = details[tid]
                approved = _read_approved_minutes(state, current["task_id"], current["task_name"])
                desired  = _render(
                    current, mapping["marker"], records, issue_refs=refs, approved_minutes=approved,
                )
                if desired == mapping["published"]:
                    continue
                try:
                    outcome, conflict = _publish(mapping, desired, False, None)
                    if conflict is None:
                        mapping.update(last_error=None, last_published_at=_now())
                        _save(state, backups)
                        if outcome == "updated" and results_by_tid[tid]["outcome"] == "unchanged":
                            results_by_tid[tid]["outcome"] = "updated"
                except RemoteError:
                    pass

        overview_result = None
        overview_failed = False
        if include_overview:
            overview_result, overview_failed = _sync_overview(
                state, backups, records, host, repository, exempt_tasks,
            )

        summary = {
            "created":   0,
            "recreated": 0,
            "updated":   0,
            "unchanged": 0,
            "conflict":  0,
            "failed":    0,
        }
        for item in results:
            summary[item["outcome"]] += 1

        any_failed = summary["conflict"] > 0 or summary["failed"] > 0 or overview_failed
        document   = {
            "outcome":    "partial" if any_failed else "completed",
            "repository": repository,
            "host":       host,
            "summary":    summary,
            "results":    results,
            "overview":   overview_result,
        }
        return document, any_failed
    finally:
        file_lock.flock(descriptor, file_lock.LOCK_UN)
        os.close(descriptor)


def _new_mapping(task_id: str, host: str, repository: str) -> dict[str, Any]:
    """Build a fresh uncreated mapping entry with a unique body marker."""
    return {
        "task_id":           task_id,
        "adapter":           "github",
        "host":              host,
        "repository":        repository,
        "marker":            secrets.token_hex(16),
        "issue":             None,
        "published":         None,
        "pending_since":     _now(),
        "last_error":        None,
        "last_published_at": None,
    }


def _find_mapping(
    backups: list[dict[str, Any]],
    task_id: str,
    host: str,
    repository: str,
) -> dict[str, Any] | None:
    """Return the mapping for ``(task_id, host, repository)``, or None."""
    return next(
        (
            item for item in backups
            if (item["task_id"], item["host"], item["repository"]) == (task_id, host, repository)
        ),
        None,
    )


def _publish_with_recreate(
    state: Path,
    backups: list[dict[str, Any]],
    mapping: dict[str, Any],
    render_desired: Callable[[str], dict[str, str]],
    retry: bool,
    confirm_remote: str | None,
) -> tuple[str, dict[str, Any] | None]:
    """Publish one mapping, recreating it with a fresh marker on HTTP 410."""
    desired = render_desired(mapping["marker"])
    try:
        return _publish(mapping, desired, retry, confirm_remote)
    except IssueDeleted:
        # Persist the recreation intent with a fresh marker before creating,
        # so a retry adopts that Issue instead of a second.
        mapping.update(
            marker         = secrets.token_hex(16),
            issue          = None,
            published      = None,
            pending_since  = _now(),
            replaced_issue = {
                "number": mapping["issue"]["number"],
                "url":    mapping["issue"]["url"],
            },
        )
        _save(state, backups)
        desired = render_desired(mapping["marker"])
        return _publish(mapping, desired, False, None)


def _cascade_refresh(
    state: Path,
    backups: list[dict[str, Any]],
    records: dict[str, dict[str, Any]],
    mapping: dict[str, Any],
    task_id: str,
    *,
    created_or_recreated: bool,
) -> list[dict[str, Any]]:
    """Silently refresh mapped ancestor Summaries and newly linked 1-hop neighbors.

    Each target is updated in its own resolved repository on the same host only
    when its newly rendered copy differs from its last published baseline. A
    remote-edit conflict or request failure skips that target without failing
    the primary backup.
    """
    host       = mapping["host"]
    repository = mapping["repository"]
    candidates: list[str] = []

    parent = records[task_id]["parent_id"]
    while parent is not None and parent in records:
        candidates.append(parent)
        parent = records[parent]["parent_id"]

    if created_or_recreated:
        candidates.extend(records[task_id]["children"])
        candidates.extend(records[task_id]["dependencies"])
        candidates.extend(records[task_id]["replaced_by"])
        for other_id, record in sorted(records.items(), key=lambda item: int(item[0])):
            if task_id in record["dependencies"] or task_id in record["replaced_by"]:
                candidates.append(other_id)

    targets: list[tuple[str, dict[str, Any]]] = []
    for other_id in dict.fromkeys(candidates):
        if other_id == task_id or other_id not in records:
            continue
        other_mapping = _partner(backups, other_id, mapping) or _choose(backups, other_id, host, repository)
        if other_mapping is None or other_mapping["issue"] is None:
            continue
        targets.append((other_id, other_mapping))

    if not targets:
        return []

    detail_graph = read_graph(state, "full", details=[other_id for other_id, _ in targets])
    details      = detail_graph["details"]
    cascaded: list[dict[str, Any]] = []

    for other_id, other_mapping in targets:
        other_repo     = other_mapping["repository"]
        other_refs     = _issue_refs(backups, host, other_repo, records)
        other_task     = details[other_id]
        other_approved = _read_approved_minutes(state, other_task["task_id"], other_task["task_name"])
        other_desired  = _render(
            other_task,
            other_mapping["marker"],
            records,
            issue_refs=other_refs,
            approved_minutes=other_approved,
        )
        if other_desired == other_mapping["published"]:
            continue
        try:
            outcome, conflict = _publish(other_mapping, other_desired, False, None)
        except RemoteError as error:
            cascaded.append({
                "task_id":    other_id,
                "repository": other_repo,
                "outcome":    "failed",
                "error":      str(error),
            })
            continue
        if conflict is not None:
            cascaded.append({
                "task_id":    other_id,
                "repository": other_repo,
                "outcome":    "conflict",
            })
            continue
        other_mapping.update(last_error=None, last_published_at=_now())
        _save(state, backups)
        cascaded.append({
            "task_id":      other_id,
            "repository":   other_repo,
            "issue_number": other_mapping["issue"]["number"],
            "outcome":      outcome,
        })
    return cascaded


def _sync_overview(
    state: Path,
    backups: list[dict[str, Any]],
    records: dict[str, dict[str, Any]],
    host: str,
    repository: str,
    exempt_tasks: frozenset[str],
) -> tuple[dict[str, Any], bool]:
    """Create or refresh the standing ``__overview__`` Issue for ``(host, repository)``."""
    mapping = _find_mapping(backups, _OVERVIEW_TASK_ID, host, repository)
    retry   = mapping is not None
    if mapping is None:
        mapping = _new_mapping(_OVERVIEW_TASK_ID, host, repository)
        backups.append(mapping)
        _save(state, backups)

    def render_overview(marker: str) -> dict[str, str]:
        refs = _issue_refs(backups, host, repository, records)
        return _render_overview(records, marker, refs, exempt_tasks)

    try:
        outcome, conflict = _publish_with_recreate(
            state, backups, mapping, render_overview, retry, None,
        )
    except RemoteError as error:
        mapping["last_error"] = {"at": _now(), "message": str(error)}
        _save(state, backups)
        return {"outcome": "failed", "error": str(error), "backup": mapping}, True

    if conflict is not None:
        mapping["last_error"] = {
            "at":      _now(),
            "message": "remote Issue changed since the last backup",
        }
        _save(state, backups)
        return {"outcome": "conflict", **conflict, "backup": mapping}, True

    mapping.update(last_error=None, last_published_at=_now())
    replaced = mapping.pop("replaced_issue", None)
    _save(state, backups)
    if replaced is not None:
        return {"outcome": "recreated", "replaced_issue": replaced, "backup": mapping}, False
    return {"outcome": outcome, "backup": mapping}, False


def _publish(
    mapping: dict[str, Any],
    desired: dict[str, str],
    retry: bool,
    confirm_remote: str | None,
) -> tuple[str, dict[str, Any] | None]:
    """Create or update the mapped Issue; return the outcome or a conflict report.

    Raises
    ------
    IssueDeleted
        When reading the mapped Issue answers HTTP 410 (deleted).
    """
    host, base = mapping["host"], "repos/{0}/issues".format(mapping["repository"])
    outcome    = "updated"
    if mapping["issue"] is None:
        outcome = "created"
        found   = _find_created(mapping) if retry else None
        posted  = found is None
        if posted:
            found = gh_api(host, "POST", base, {"title": desired["title"], "body": desired["body"]})
        mapping["issue"] = {
            "number":  found["number"],
            "id":      found["id"],
            "node_id": found["node_id"],
            "url":     found["html_url"],
        }
        mapping["published"] = _content(found)

        # A fresh open Issue already matches; an adopted one may predate local edits.
        if posted and desired["state"] == "open":
            return outcome, None

    try:
        remote = gh_api(host, "GET", "{0}/{1}".format(base, mapping["issue"]["number"]))
    except RemoteError as error:
        # Only GitHub's explicit deletion answer; every other error is unchanged.
        if type(error) is not RemoteError or "(HTTP 410)" not in str(error):
            raise
        raise IssueDeleted(str(error)) from error
    if mapping["issue"]["node_id"] is None:
        # One-time imported mappings know the confirmed URL/number, not an
        # invented object ID or a full published baseline. Read only that Issue.
        if (
            remote.get("number") != mapping["issue"]["number"]
            or remote.get("html_url") != mapping["issue"]["url"]
            or type(remote.get("id")) is not int
            or not isinstance(remote.get("node_id"), str)
            or not remote["node_id"]
        ):
            raise RemoteError("the imported Issue URL does not match the remote object")
        mapping["issue"].update(id=remote["id"], node_id=remote["node_id"])
    if remote["node_id"] != mapping["issue"]["node_id"]:
        raise RemoteError("the mapped Issue number now refers to a different remote object")
    current   = _content(remote)
    digest    = hashlib.sha256(json.dumps(current, sort_keys=True).encode()).hexdigest()
    published = mapping["published"] or {}
    if current != mapping["published"] and confirm_remote != digest:
        return "conflict", {
            "remote_digest": digest,
            "differences":   {
                field: {
                    "published": published.get(field),
                    "remote":    current[field],
                    "local":     desired[field],
                }
                for field in _FIELDS if current[field] != published.get(field)
            },
        }
    if current == desired:
        mapping["published"] = current
        return ("unchanged" if outcome == "updated" else outcome), None
    patched = gh_api(host, "PATCH", "{0}/{1}".format(base, mapping["issue"]["number"]), desired)
    mapping["published"] = _content(patched)
    return outcome, None


def _link(
    backups: list[dict[str, Any]],
    mapping: dict[str, Any],
    records: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Make the mapped Issue's Sub-issue relations follow the local parent and children.

    Remote Issues are resolved only through mappings of the same host, in any
    repository (see ``_partner``), and only relations between mapped Issues
    are written: a Task without a local parent is detached from a mapped
    remote parent, and a child under a different mapped parent is moved. A
    remote parent that is not mapped is reported, never changed; an unmapped
    endpoint is reported as pending. Each request goes to the repository of
    the Issue it names, and a remote parent is identified by its id or URL,
    because Issue numbers repeat across repositories. An Issue number in
    another repository than ``mapping`` is accompanied by
    ``<field>_repository`` (``parent``, ``child``, ``previous_parent`` or
    ``remote_parent``).
    """
    host, repository = mapping["host"], mapping["repository"]
    known = [
        item for item in backups
        if item["task_id"] != _OVERVIEW_TASK_ID and item["issue"] is not None and item["host"] == host
    ]

    def owner(issue: dict[str, Any]) -> dict[str, Any] | None:
        return next(
            (
                item for item in known
                if item["issue"]["id"] == issue["id"] or item["issue"]["url"] == issue["html_url"]
            ),
            None,
        )

    def remote_parent(child: dict[str, Any]) -> dict[str, Any] | None:
        try:
            return gh_api(host, "GET", "repos/{0}/issues/{1}/parent".format(
                child["repository"], child["issue"]["number"]))
        except RemoteError as error:
            if "HTTP 404" not in str(error):
                raise
            return None

    def where(entry: dict[str, Any], field: str, other: str) -> None:
        if other != repository:
            entry[field + "_repository"] = other

    task_id = mapping["task_id"]
    report  = []
    if not records[task_id]["parent_id"]:
        current = remote_parent(mapping)
        if current is not None:
            previous = owner(current)
            entry    = {"parent": None, "child": task_id}
            report.append(entry)
            if previous is None:
                entry.update(outcome="other-parent", remote_parent_issue=current["number"])
                where(entry, "remote_parent", _repository_of(current))
            else:
                gh_api(host, "DELETE", "repos/{0}/issues/{1}/sub_issue".format(
                    previous["repository"], previous["issue"]["number"]),
                    {"sub_issue_id": mapping["issue"]["id"]})
                entry.update(
                    outcome               = "unlinked",
                    previous_parent       = previous["task_id"],
                    previous_parent_issue = previous["issue"]["number"],
                )
                where(entry, "previous_parent", previous["repository"])
    parent_id = records[task_id]["parent_id"]
    pairs = [(parent_id, _partner(backups, parent_id, mapping), task_id, mapping)] if parent_id else []
    for child_id in records[task_id]["children"]:
        child = _partner(backups, child_id, mapping)
        if child is not None:
            pairs.append((task_id, mapping, child_id, child))
    for parent_id, parent, child_id, child in pairs:
        entry = {"parent": parent_id, "child": child_id}
        report.append(entry)
        if parent is None:
            entry["outcome"] = "pending"
            continue
        current  = remote_parent(child)
        previous = owner(current) if current is not None else None
        if current is not None and previous is parent:
            entry["outcome"] = "unchanged"
        elif current is not None and previous is None:
            entry.update(
                outcome               = "other-parent",
                expected_parent_issue = parent["issue"]["number"],
                remote_parent_issue   = current["number"],
            )
            where(entry, "remote_parent", _repository_of(current))
        else:
            payload = {"sub_issue_id": child["issue"]["id"]}
            if current is not None:
                payload["replace_parent"] = True
                entry.update(
                    previous_parent       = previous["task_id"],
                    previous_parent_issue = previous["issue"]["number"],
                )
                where(entry, "previous_parent", previous["repository"])
            gh_api(host, "POST", "repos/{0}/issues/{1}/sub_issues".format(
                parent["repository"], parent["issue"]["number"]), payload)
            entry["outcome"] = "linked" if current is None else "moved"
        where(entry, "parent", parent["repository"])
        where(entry, "child", child["repository"])
    return report


def _choose(
    backups: list[dict[str, Any]],
    task_id: str,
    host: str,
    preferred: str,
) -> dict[str, Any] | None:
    """Return Task ``task_id``'s mapping on ``host``: the one in ``preferred``, else its only one."""
    if task_id == _OVERVIEW_TASK_ID:
        return None
    candidates = [
        item for item in backups
        if item["task_id"] != _OVERVIEW_TASK_ID and (item["task_id"], item["host"]) == (task_id, host)
    ]
    chosen = [item for item in candidates if item["repository"] == preferred] or candidates
    return chosen[0] if len(chosen) == 1 else None


def _partner(
    backups: list[dict[str, Any]],
    task_id: str,
    mapping: dict[str, Any],
) -> dict[str, Any] | None:
    """Return the published mapping of ``task_id`` related to ``mapping``, or None.

    Each side chooses the other Task's mapping on the same host, preferring
    its own repository; the two mappings are related only when each is the
    other's choice, so every backup sees the same relation and a Task mapped
    in several repositories never moves a child between its own Issues.
    """
    if task_id == _OVERVIEW_TASK_ID or mapping["task_id"] == _OVERVIEW_TASK_ID:
        return None
    partner = _choose(backups, task_id, mapping["host"], mapping["repository"])
    if partner is None or partner["issue"] is None:
        return None
    if _choose(backups, mapping["task_id"], mapping["host"], partner["repository"]) is not mapping:
        return None
    return partner


def _issue_refs(
    backups: list[dict[str, Any]],
    host: str,
    current_repository: str,
    records: dict[str, dict[str, Any]],
) -> dict[str, str]:
    """Resolve clickable GitHub Issue references for mapped real Tasks on ``host``.

    A Task mapped in ``current_repository`` resolves to ``#<number>``; one
    uniquely mapped in another repository on ``host`` resolves to
    ``<owner>/<repo>#<number>``. The reserved ``__overview__`` entry is ignored.
    """
    refs: dict[str, str] = {}
    for task_id in records:
        if task_id == _OVERVIEW_TASK_ID:
            continue
        chosen = _choose(backups, task_id, host, current_repository)
        if chosen is None or chosen["issue"] is None:
            continue
        number = chosen["issue"]["number"]
        if chosen["repository"] == current_repository:
            refs[task_id] = "#{0}".format(number)
        else:
            refs[task_id] = "{0}#{1}".format(chosen["repository"], number)
    return refs


def _repository_of(issue: dict[str, Any]) -> str:
    """Return ``owner/name`` from a remote Issue's ``html_url``."""
    return "/".join(urlsplit(issue["html_url"]).path.split("/")[1:3])


def _find_created(mapping: dict[str, Any]) -> dict[str, Any] | None:
    """Find the Issue an interrupted attempt created, by its unique body marker only."""
    # ponytail: one page of 100 recent Issues; page further if a repository
    # receives more than that within the hour before a retried creation.
    since = datetime.fromisoformat(mapping["pending_since"]) - timedelta(hours=1)
    path  = "repos/{0}/issues?state=all&sort=created&direction=desc&per_page=100&since={1}".format(
        mapping["repository"], since.strftime("%Y-%m-%dT%H:%M:%SZ"))
    line  = _marker_line(mapping)
    for issue in gh_api(mapping["host"], "GET", path):
        if "pull_request" not in issue and line in (issue.get("body") or "").splitlines():
            return issue
    return None


def _read_approved_minutes(state: Path, task_id: str, task_name: str) -> float:
    """Return live approved budget extension minutes for one Task, or ``0.0``."""
    path = state / "tasks" / "{0}-{1}".format(task_id, task_name) / "execution-budget.yml"
    if path.is_symlink() or not path.is_file():
        return 0.0
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError):
        return 0.0
    if not isinstance(document, dict):
        return 0.0
    value = document.get("approved_minutes", 0)
    if (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value > 0
    ):
        return float(value)
    return 0.0


def _format_minutes(value: int | float) -> str:
    """Format minute counts without trailing ``.0`` for whole numbers."""
    rounded = round(float(value), 2)
    return str(int(rounded)) if rounded.is_integer() else str(rounded)


def _render(
    task: dict[str, Any],
    marker: str,
    records: dict[str, dict[str, Any]],
    issue_refs: dict[str, str] | None = None,
    approved_minutes: float = 0.0,
) -> dict[str, str]:
    """Build the remote copy from explicit Task definition and state fields only.

    ``issue_refs`` supplies clickable GitHub Issue references (``#N`` or
    ``owner/name#N``) for metadata rows and Mermaid diagrams. An execution
    budget is shown in the metadata table and a collapsed details block instead
    of as raw front matter, so no ``---`` line follows text and turns it into a
    heading. When ``approved_minutes`` is positive, the Budget row and budget
    details card show the effective total alongside the live approved increment.
    """
    refs = issue_refs or {}

    budget, text = _budget_and_text(task["body"])
    status       = task["status"]
    mark         = _MARKS.get(status, "🔄") if task["disposition"] == "active" else "➖"
    parent_value = _ref_id(task["parent_id"], refs) if task["parent_id"] else "none"
    dep_items    = []
    for key in task["dependencies"]:
        ref      = refs.get(key)
        artifact = task["dependency_artifacts"].get(key)
        if ref and artifact:
            dep_items.append("`{0}` ({1} · {2})".format(key, ref, artifact))
        elif ref:
            dep_items.append("`{0}` ({1})".format(key, ref))
        elif artifact:
            dep_items.append("`{0}` ({1})".format(key, artifact))
        else:
            dep_items.append("`{0}`".format(key))

    rows = [
        ("Status",       "{0} `{1}`".format(mark, status)),
        ("Disposition",  "`{0}`".format(task["disposition"])),
        ("Parent",       parent_value),
        ("Dependencies", ", ".join(dep_items) or "none"),
    ]
    if budget is not None:
        definition = budget["execution_budget"]
        initial    = definition["estimated_minutes"]["total"]
        if approved_minutes > 0:
            budget_cell = "`{0} min` (`{1} min` + `{2} min` approved) · `{3}` correction rounds".format(
                _format_minutes(initial + approved_minutes),
                _format_minutes(initial),
                _format_minutes(approved_minutes),
                definition["correction_rounds"],
            )
        else:
            budget_cell = "`{0} min` · `{1}` correction rounds".format(
                initial, definition["correction_rounds"],
            )
        rows += [
            ("Difficulty", budget["difficulty"]),
            ("Budget",     budget_cell),
        ]
    if task["replaced_by"]:
        rows.append(("Replaced by", ", ".join(_ref_id(key, refs) for key in task["replaced_by"])))

    children = records.get(task["task_id"], {}).get("children", [])
    body = "\n".join([
        _marker_line({"marker": marker, "task_id": task["task_id"]}),
        "> **GraphTraj Task `{0}`** (`{1}`) · Local Task is authoritative; "
        "remote edits are not imported.".format(task["task_id"], task["task_name"]),
        "",
        "| Field | Value |",
        "| --- | --- |",
        *("| {0} | {1} |".format(name, _cell(value)) for name, value in rows),
        *_progress(records, children, refs),
        *(_budget_details(budget, approved_minutes=approved_minutes) if budget is not None else []),
        *_micro_neighborhood(task, records, refs),
        "",
        "---",
        "",
        _without_title(text, task["title"]),
    ])
    closed = task["status"] == "integrated" or not task["active"]
    return {"title": task["title"], "body": body, "state": "closed" if closed else "open"}


def _render_overview(
    records: dict[str, dict[str, Any]],
    marker: str,
    issue_refs: dict[str, str] | None = None,
    exempt_tasks: frozenset[str] = frozenset(),
) -> dict[str, str]:
    """Render the standing open Macro Project Task Graph Overview Issue.

    Non-exempt top-level Tasks form the macro units; Summary units fold their
    children into one node carrying ``completed/required children``. When more
    than ``MAX_MACRO_NODES`` top-level units exist, unfinished units, their
    immediate upstream top-level prerequisites and the most recent remaining
    units stay visible while older units fold into a single ``Earlier History``
    node.
    """
    refs = issue_refs or {}

    def top_unit(key: str) -> str | None:
        current: str | None = key
        while current is not None and current in records:
            parent = records[current].get("parent_id")
            if parent is None:
                return None if current in exempt_tasks else current
            current = parent
        return None

    active_unfinished = sum(
        1 for rec in records.values()
        if rec["disposition"] == "active" and rec["status"] != "integrated"
    )
    completed_count = sum(
        1 for rec in records.values()
        if rec["disposition"] == "active" and rec["status"] == "integrated"
    )
    retired_count = sum(1 for rec in records.values() if rec["disposition"] != "active")
    top_units     = sorted(
        (key for key, rec in records.items() if rec["parent_id"] is None and key not in exempt_tasks),
        key=int,
    )

    # Project cross-unit dependencies and replacements onto top-level units.
    dep_artifacts: dict[tuple[str, str], list[str]] = {}
    repl_edges:    set[tuple[str, str]]             = set()
    for dst_id in sorted(records, key=int):
        rec      = records[dst_id]
        dst_unit = top_unit(dst_id)
        if dst_unit is None:
            continue
        for src_id in rec["dependencies"]:
            src_unit = top_unit(src_id)
            if src_unit is None or src_unit == dst_unit:
                continue
            artifacts = dep_artifacts.setdefault((src_unit, dst_unit), [])
            artifact  = (rec.get("dependency_artifacts") or {}).get(src_id)
            if artifact and artifact not in artifacts:
                artifacts.append(artifact)
        for target_id in rec.get("replaced_by", ()):
            target_unit = top_unit(target_id)
            if target_unit is not None and target_unit != dst_unit:
                repl_edges.add((dst_unit, target_unit))

    if len(top_units) <= MAX_MACRO_NODES:
        visible_set  = set(top_units)
        folded_units: list[str] = []
    else:
        unfinished = {
            unit for unit in top_units
            if records[unit]["disposition"] == "active" and records[unit]["status"] != "integrated"
        }
        upstream = (
            {src for src, dst in dep_artifacts if dst in unfinished}
            | {src for src, dst in repl_edges if dst in unfinished}
        )
        required_visible = unfinished | upstream
        if len(required_visible) >= MAX_MACRO_NODES:
            visible_set = required_visible
        else:
            remaining   = [unit for unit in top_units if unit not in required_visible]
            slots       = MAX_MACRO_NODES - len(required_visible)
            visible_set = required_visible | set(remaining[-slots:])
        folded_units = [unit for unit in top_units if unit not in visible_set]

    folded_set    = set(folded_units)
    visible_units = [unit for unit in top_units if unit in visible_set]

    lines = [
        _marker_line({"task_id": _OVERVIEW_TASK_ID, "marker": marker}),
        "> **GraphTraj Project Overview** · Local Task Graph is authoritative; "
        "remote edits are not imported. Click any `#Issue` link below to drill "
        "into a stage's local summary DAG.",
        "",
        "| Metric | Count |",
        "| --- | --- |",
        "| Active Unfinished Tasks | {0} |".format(active_unfinished),
        "| Completed (`integrated`) Tasks | {0} |".format(completed_count),
        "| Milestones / Top-level Stages | {0} |".format(len(top_units)),
        "| Retired (`cancelled` / `superseded`) | {0} |".format(retired_count),
        "",
        "## Macro Task Graph",
        "",
    ]

    if not top_units:
        lines.append("No non-exempt top-level Tasks are registered yet.")
    else:
        child_counts: dict[str, tuple[int, int]] = {}
        for unit in visible_units:
            children = records[unit].get("children") or []
            if children:
                required   = [child for child in children if child in records and records[child]["disposition"] == "active"]
                integrated = [child for child in required if records[child]["status"] == "integrated"]
                child_counts[unit] = (len(integrated), len(required))

        lines += ["```mermaid", "flowchart LR"]
        if folded_units:
            folded_integrated = sum(
                1 for unit in folded_units
                if records[unit]["disposition"] == "active" and records[unit]["status"] == "integrated"
            )
            lines.append(
                '  H["📦 Earlier History<br/>{0} top-level stages/tasks ({1} integrated)"]'.format(
                    len(folded_units), folded_integrated,
                )
            )
        for unit in visible_units:
            record = records[unit]
            state  = record["status"] if record["disposition"] == "active" else record["disposition"]
            if unit in child_counts:
                done, req = child_counts[unit]
                detail    = "{0} · {1}/{2} children".format(state, done, req)
            else:
                detail = state
            lines.append(_mermaid_node(unit, record, detail, refs.get(unit)))

        folded_targets = sorted(
            {
                dst for src, dst in (*dep_artifacts.keys(), *repl_edges)
                if src in folded_set and dst in visible_set
            },
            key=int,
        )
        for dst in folded_targets:
            lines.append("  H --> T{0}".format(dst))

        for (src, dst), artifacts in sorted(
            dep_artifacts.items(), key=lambda item: (int(item[0][0]), int(item[0][1])),
        ):
            if src not in visible_set or dst not in visible_set:
                continue
            label = _macro_edge_label(artifacts)
            edge  = '|"{0}"|'.format(label) if label else ""
            lines.append("  T{0} -->{1} T{2}".format(src, edge, dst))

        for src, dst in sorted(repl_edges, key=lambda edge: (int(edge[0]), int(edge[1]))):
            if src in visible_set and dst in visible_set:
                lines.append('  T{0} -->|"replaced by"| T{1}'.format(src, dst))

        lines += [
            "```",
            "",
            "Legend: ✅ integrated · 🔄 in progress · ⏳ pending or ready · ⛔ blocked or escalated "
            "· ➖ retired. Click a stage `#Issue` link in the index below to view its local summary DAG.",
            "",
            "## Stage & Top-Level Index",
            "",
            "| Task | Issue | Type | Status | Title |",
            "| --- | --- | --- | --- | --- |",
        ]
        for unit in visible_units:
            record = records[unit]
            state  = record["status"] if record["disposition"] == "active" else record["disposition"]
            mark   = _MARKS.get(state, "🔄") if record["disposition"] == "active" else "➖"
            if unit in child_counts:
                done, req = child_counts[unit]
                unit_type = "Summary ({0}/{1})".format(done, req)
            else:
                unit_type = "Task"
            lines.append("| `{0}` | {1} | {2} | {3} `{4}` | {5} |".format(
                unit,
                refs.get(unit, "—"),
                unit_type,
                mark,
                state,
                _cell(record["title"]),
            ))

    return {"title": _OVERVIEW_TITLE, "body": "\n".join(lines) + "\n", "state": "open"}


def _macro_edge_label(artifacts: list[str]) -> str:
    """Summarize cross-unit dependency artifacts safely within the Mermaid length cap."""
    if not artifacts:
        return ""
    if len(artifacts) == 1:
        raw = artifacts[0]
        if len(raw) > _MAX_MACRO_EDGE_LEN:
            raw = raw[:_MAX_MACRO_EDGE_LEN - 3].rstrip() + "..."
    else:
        suffix    = " (+{0} more)".format(len(artifacts) - 1)
        first     = artifacts[0]
        max_first = _MAX_MACRO_EDGE_LEN - len(suffix)
        if len(first) > max_first:
            first = first[:max(1, max_first - 3)].rstrip() + "..."
        raw = first + suffix
    return _mermaid_text(raw)


def _mermaid_node(
    task_id: str,
    record: dict[str, Any],
    detail: str,
    ref: str | None = None,
) -> str:
    """Format one Mermaid ``flowchart`` node with same-repo ``(#N)`` or cross-repo ref."""
    state   = record["status"] if record["disposition"] == "active" else record["disposition"]
    mark    = _MARKS.get(state, "🔄") if record["disposition"] == "active" else "➖"
    title   = record["title"].replace('"', "#quot;")
    id_part = "{0} ({1})".format(task_id, ref) if ref and ref.startswith("#") else task_id
    where   = "<br/>" + ref if ref and not ref.startswith("#") else ""
    return '  T{0}["{1} {2} {3}<br/>{4}{5}"]'.format(task_id, mark, id_part, title, detail, where)


def _budget_and_text(body: str) -> tuple[dict[str, Any] | None, str]:
    """Return the body's execution budget and the Markdown left to show.

    A registered body starts either without front matter or with a valid
    budget, which is shown structurally and removed from the text.
    """
    budget = read_execution_budget(body)
    if budget is None:
        return None, body
    return budget.definition, split_execution_budget_front_matter(body)[2]


def _budget_details(
    budget: dict[str, Any],
    approved_minutes: float = 0.0,
) -> list[str]:
    """Render one execution budget as a collapsed field table."""
    definition = budget["execution_budget"]
    minutes    = definition["estimated_minutes"]
    rows = [
        ("Difficulty",        budget["difficulty"]),
        ("Difficulty reason", budget["difficulty_reason"]),
        ("Estimated minutes", " · ".join(
            "{0} `{1}`".format(name, value)
            for name, value in [("total", minutes["total"]),
                                *((name, value) for name, value in minutes.items() if name != "total")])),
    ]
    if approved_minutes > 0:
        rows.append((
            "Approved extension",
            "+`{0} min` (effective total `{1} min`)".format(
                _format_minutes(approved_minutes),
                _format_minutes(minutes["total"] + approved_minutes),
            ),
        ))
    rows += [
        ("Planned sessions",  " · ".join(
            "`{0}` × {1}".format(role, count)
            for role, count in definition["planned_sessions"].items()) or "none"),
        ("Correction rounds", str(definition["correction_rounds"])),
        ("Estimation note",   definition["estimation_note"]),
    ]
    if "revision_reason" in definition:
        rows.append(("Revision reason", definition["revision_reason"]))
    rows.append(("On exceed", definition["on_exceed"]))
    return [
        "", "<details>", "<summary>Difficulty & Execution Budget Details</summary>", "",
        "| Field | Value |", "| --- | --- |",
        *("| {0} | {1} |".format(name, _cell(value)) for name, value in rows),
        "", "</details>",
    ]


def _without_title(text: str, title: str) -> str:
    """Drop a leading ``# heading`` that repeats the Issue title."""
    stripped = text.lstrip("\n")
    first, _, rest = stripped.partition("\n")
    heading = re.fullmatch(r"#[ \t]+(.*?)[ \t#]*", first.rstrip("\r"))
    if heading is not None and _plain(heading.group(1)) == _plain(title):
        return rest.lstrip("\n")
    return stripped


def _plain(text: str) -> str:
    """Return heading text without backticks and surrounding whitespace."""
    return text.replace("`", "").strip()


def _ref_id(task_id: str, issue_refs: dict[str, str] | None) -> str:
    """Render one local Task ID with its clickable Issue reference when mapped."""
    if issue_refs and task_id in issue_refs:
        return "`{0}` ({1})".format(task_id, issue_refs[task_id])
    return "`{0}`".format(task_id)


def _cell(value: object) -> str:
    """Keep one value inside its Markdown table cell."""
    return str(value).strip().replace("|", "\\|").replace("\n", "<br>")


def _progress(
    records: dict[str, dict[str, Any]],
    children: list[str],
    issue_refs: dict[str, str] | None = None,
) -> list[str]:
    """Render a summary's child progress, local DAG and clickable child index table.

    ``issue_refs`` supplies ``#N`` or ``owner/name#N`` references for nodes and
    the child table.
    """
    if not children:
        return []
    refs = issue_refs or {}

    # Required children are the active ones; superseded or cancelled children
    # are shown but not counted, and their replacements are counted instead.
    required   = [key for key in children if records[key]["disposition"] == "active"]
    integrated = [key for key in required if records[key]["status"] == "integrated"]
    lines = [
        "",
        "## Local Summary DAG",
        "",
        "Integrated required children: {0} / {1}".format(len(integrated), len(required)),
        "",
        "```mermaid",
        "flowchart LR",
    ]
    # External prerequisites appear as context nodes; they are not counted.
    inputs = [
        source for key in children for source in records[key]["dependencies"]
        if source not in children
    ]
    for key in dict.fromkeys([*inputs, *children]):
        record       = records[key]
        state        = record["status"] if record["disposition"] == "active" else record["disposition"]
        sub_children = record.get("children") or []
        if sub_children:
            sub_req  = [child for child in sub_children if child in records and records[child]["disposition"] == "active"]
            sub_done = [child for child in sub_req if records[child]["status"] == "integrated"]
            detail   = "{0} · {1}/{2} sub-tasks".format(state, len(sub_done), len(sub_req))
        else:
            detail = state
        lines.append(_mermaid_node(key, record, detail, refs.get(key)))

    # A recorded dependency artifact labels its edge; legacy edges stay bare.
    for key in children:
        for source in records[key]["dependencies"]:
            artifact = records[key]["dependency_artifacts"].get(source)
            label    = '|"{0}"|'.format(_mermaid_text(artifact)) if artifact else ""
            lines.append("  T{0} -->{1} T{2}".format(source, label, key))

    lines += [
        "```",
        "",
        "Legend: ✅ integrated · 🔄 in progress (implementing, reviewing, reworking or "
        "integrating) · ⏳ pending or ready · ⛔ blocked or escalated · ➖ not required "
        "(superseded or cancelled). An arrow points from a dependency to the Task that needs it; "
        "its label names the deliverable consumed.",
        "",
        "| Task | Issue | Status | Title |",
        "| --- | --- | --- | --- |",
    ]
    for key in children:
        record = records[key]
        state  = record["status"] if record["disposition"] == "active" else record["disposition"]
        mark   = _MARKS.get(state, "🔄") if record["disposition"] == "active" else "➖"
        lines.append("| `{0}` | {1} | {2} `{3}` | {4} |".format(
            key, refs.get(key, "—"), mark, state, _cell(record["title"]),
        ))
    return lines


def _micro_neighborhood(
    task: dict[str, Any],
    records: dict[str, dict[str, Any]],
    issue_refs: dict[str, str] | None = None,
) -> list[str]:
    """Render a collapsed 1-hop dependency subgraph for a connected leaf Task."""
    task_id = task["task_id"]
    if records.get(task_id, {}).get("children"):
        return []

    refs = issue_refs or {}
    upstream_deps = [
        dep for dep in task.get("dependencies", ())
        if dep != task_id and dep in records and "title" in records[dep]
    ]
    replaced_preds = sorted(
        (
            key for key, rec in records.items()
            if key != task_id and "title" in rec and task_id in (rec.get("replaced_by") or ())
        ),
        key=int,
    )
    downstream_consumers = sorted(
        (
            key for key, rec in records.items()
            if key != task_id and "title" in rec and task_id in (rec.get("dependencies") or ())
        ),
        key=int,
    )
    replaced_targets = [
        target for target in task.get("replaced_by", ())
        if target != task_id and target in records and "title" in records[target]
    ]

    upstream   = list(dict.fromkeys([*upstream_deps, *replaced_preds]))
    downstream = list(dict.fromkeys([*downstream_consumers, *replaced_targets]))
    if not upstream and not downstream:
        return []

    lines = [
        "",
        "<details>",
        "<summary>Local Dependency Subgraph (1-hop)</summary>",
        "",
        "```mermaid",
        "flowchart LR",
    ]
    for key in dict.fromkeys([*upstream, task_id, *downstream]):
        record = task if key == task_id else records[key]
        state  = record["status"] if record["disposition"] == "active" else record["disposition"]
        lines.append(_mermaid_node(key, record, state, refs.get(key)))

    for dep in upstream_deps:
        artifact = (task.get("dependency_artifacts") or {}).get(dep)
        label    = '|"{0}"|'.format(_mermaid_text(artifact)) if artifact else ""
        lines.append("  T{0} -->{1} T{2}".format(dep, label, task_id))
    for pred in replaced_preds:
        lines.append('  T{0} -->|"replaced by"| T{1}'.format(pred, task_id))
    for consumer in downstream_consumers:
        artifact = (records[consumer].get("dependency_artifacts") or {}).get(task_id)
        label    = '|"{0}"|'.format(_mermaid_text(artifact)) if artifact else ""
        lines.append("  T{0} -->{1} T{2}".format(task_id, label, consumer))
    for target in replaced_targets:
        lines.append('  T{0} -->|"replaced by"| T{1}'.format(task_id, target))

    lines += [
        "  style T{0} stroke-width:3px".format(task_id),
        "```",
        "",
        "</details>",
    ]
    return lines


def _mermaid_text(text: str) -> str:
    """Return text safe inside a quoted Mermaid label on GitHub and GitLab.

    Characters that end a label, open a shape or start HTML become Mermaid
    entity codes; ``#`` goes first so existing text cannot form a code.

    Examples
    --------
    >>> _mermaid_text('a "b" | <c> [d]')
    'a #quot;b#quot; #124; #lt;c#gt; #91;d#93;'
    """
    for character, code in (
        ("#", "#35;"), ('"', "#quot;"), ("|", "#124;"), ("<", "#lt;"),
        (">", "#gt;"), ("[", "#91;"), ("]", "#93;"), ("`", "#96;"),
    ):
        text = text.replace(character, code)
    return text


def _marker_line(mapping: dict[str, Any]) -> str:
    """Return the hidden body line identifying this mapping's created Issue."""
    if mapping["task_id"] == _OVERVIEW_TASK_ID:
        return "<!-- graphtraj-project-overview marker={0} -->".format(mapping["marker"])
    return "<!-- graphtraj-task-backup task={0} marker={1} -->".format(
        mapping["task_id"], mapping["marker"],
    )


def _content(issue: dict[str, Any]) -> dict[str, str]:
    """Return the published fields of one remote Issue, normalizing line endings."""
    return {
        "title": issue["title"],
        "body":  (issue.get("body") or "").replace("\r\n", "\n"),
        "state": issue["state"],
    }


def _load(state: Path) -> list[dict[str, Any]]:
    """Read the project's mapping list; a missing file means no mappings."""
    path = state / "task-backups.yml"
    if not path.is_file():
        return []
    return yaml.safe_load(path.read_text(encoding="utf-8"))["backups"]


def _save(state: Path, backups: list[dict[str, Any]]) -> None:
    """Atomically replace the mapping list."""
    path      = state / "task-backups.yml"
    temporary = path.with_name(".task-backups.yml.tmp")
    temporary.write_text(yaml.safe_dump({"backups": backups}, sort_keys=False), encoding="utf-8")
    os.replace(temporary, path)


def _now() -> str:
    """Return the current UTC time in ISO 8601 form."""
    return datetime.now(timezone.utc).isoformat()
