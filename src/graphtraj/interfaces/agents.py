"""GraphTraj as a consumer of the independent ``agents`` control core.

Ordinary Agents are created and controlled by :class:`graftling.AgentControl`
over the tool's own data root ``<project>/.graphtraj/swarm``, with GraphTraj's
:class:`~graphtraj.execution.agent_driver.AdapterDriver` running the native
Runtime. No Task, Team, Round or Worldline event is needed for any action.

Task member Sessions created by GraphTraj delivery keep their Runner aliases,
identities, memory and real parents. ``agents`` controls them with the same
actions as ordinary Agents through their existing native Session controls;
GraphTraj delivery applies its own Task policy, such as recording Worldline
causes, before calling the same continuation. Caller identity stays with the
existing bindings: the native callback scope or the calling process tree
resolved by ``caller_alias``.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Mapping

from graftling import (
    DECISION_METHOD,
    AgentControl,
    AgentsError,
    AgentsResult,
    Binding,
    CallCancelled,
    Caller,
    Outcome,
    bind,
    default_config,
    explicit_choices,
    pause,
    read_config,
    unavailable,
)

from graphtraj.execution.runner_models import RunnerError
from graphtraj.runtimes.runtime_adapter import RuntimeAdapterError
from graftling.sessions import ConfiguredSessionArchive


# Core Agent references; anything else is a Runner alias of a Task member.
AGENT_PREFIX = "agent-"

# Polling interval of a finite wait on a Task member Session.
WAIT_INTERVAL_SECONDS = 0.2

# How often a child's end held for a running Task member checks the member's turn (477).
MEMBER_HOLD_POLL_SECONDS = 0.2
# The longest a running member's child end is held for the member's own wait (477):
# above a normal member turn; after it the end is sent once even if the turn runs on.
MEMBER_HOLD_MAX_SECONDS = 3600.0
# The daemon threads holding such ends in this process (join_holds).
_HOLDS: list = []
_HOLDS_LOCK = threading.Lock()


def join_holds(timeout: float) -> bool:
    """Wait up to ``timeout`` for this process's member holds to end; ``True`` when none is left.

    A member's Worker calls it after writing the turn's terminal record, so a
    hold sends before the Worker exits; tests use it to observe the send.
    """
    deadline = time.monotonic() + timeout
    with _HOLDS_LOCK:
        holds = list(_HOLDS)
    for thread in holds:
        thread.join(max(0.0, deadline - time.monotonic()))
    with _HOLDS_LOCK:
        _HOLDS[:] = [thread for thread in _HOLDS if thread.is_alive()]
        return not _HOLDS


def _member_idle(directory: Path) -> bool:
    """Whether a member's turn is over: its terminal ``execution.yml`` exists, or its Worker is gone."""
    if (directory / "execution.yml").is_file():
        return True
    try:
        import yaml

        pid = (yaml.safe_load((directory / "mapping.yml").read_text(encoding="utf-8")) or {}).get("worker_pid")
    except (OSError, ValueError):
        return False
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


PREVIEW_CHARACTERS = 200


def _preview(value: Any) -> Any:
    """Bound message bodies in the default listing; an explicit agent shows them."""
    if isinstance(value, dict):
        return {key: (item[:PREVIEW_CHARACTERS] + "…" if isinstance(item, str) and "message" in key
                      and len(item) > PREVIEW_CHARACTERS else _preview(item))
                for key, item in value.items()}
    if isinstance(value, list):
        return [_preview(item) for item in value]
    return value


def swarm_root(root: Path) -> Path:
    """Return the ``agents`` tool's data root inside a GraphTraj project."""
    return root / ".graphtraj" / "swarm"


def member_alias(root: Path, agent: str | None) -> str | None:
    """Return the Runner alias a Task member's core Agent record retains.

    The Worker records each Task member under the ``graphtraj-tasks`` host
    with its alias as the only driver setting; any other reference is not
    a Task member.
    """
    from graphtraj.execution.task_agents import TASK_HOST

    if not (agent or "").startswith(AGENT_PREFIX) or "/" in agent:
        return None
    registration = AgentControl(swarm_root(root), {}).registration(agent)
    if registration is None or registration["host"] != TASK_HOST:
        return None
    alias = registration["settings"].get("alias")
    return alias if isinstance(alias, str) else None


def attachment_private_paths(root: Path, directory: Path | str | None = None) -> list[Path]:
    """Return the project directories a Pi attachment is never copied from.

    A Worktree in a Worktree Directory under ``.graphtraj`` declares only its own
    private directories. That is safe because copies are also confined to the
    resolved attachment ``directory``, so the rest of ``.graphtraj`` and other
    Worktrees stay out. Any other directory or bad configuration declares it all.
    """
    from graphtraj.configuration.project_configuration import ProjectConfigurationError, load_project_configuration

    whole = [root / ".graphtraj"]
    if directory is None:
        return whole
    try:
        worktrees = load_project_configuration(root).agent_worktrees
        location = Path(directory).resolve()
        private = whole[0].resolve()
    # YAML's loader also raises ValueError and RecursionError, a link loop RuntimeError.
    except (ProjectConfigurationError, OSError, ValueError, RuntimeError):
        return whole
    if private not in worktrees.parents or worktrees not in location.parents:
        return whole
    worktree = worktrees / location.relative_to(worktrees).parts[0]
    return [worktree / ".graphtraj", worktree / ".codex"]


# GraphTraj turns saving on only where the user has made no explicit choice.
ARCHIVE_DEFAULTS = {"save_normalized_sessions": True}


def archive_choices(root: Path) -> dict[str, bool]:
    """Return the effective tool-owned archive choices without writing them."""
    return {**read_config(swarm_root(root)), **ARCHIVE_DEFAULTS,
            **explicit_choices(swarm_root(root))}


def configured_archive(root: Path) -> ConfiguredSessionArchive:
    """Bind GraphTraj to the tool-owned archive choices without overriding users."""
    directory = swarm_root(root)
    default_config(directory, **ARCHIVE_DEFAULTS)
    return ConfiguredSessionArchive(directory, **read_config(directory))


# Version of GraphTraj's own ``extra_fields.graphtraj`` header namespace.
EXTRA_FIELDS_VERSION = 1


def archive_project(archive: ConfiguredSessionArchive) -> str:
    """Return the project whose ``swarm_root`` holds ``archive``."""
    return str(Path(archive.root).parents[1])


def graphtraj_fields(
    project_id: str,
    agent_id: str,
    task_ids: list[str] | tuple[str, ...] = (),
    extra_fields: Mapping[str, Any] | None = None,
) -> dict:
    """Return a header ``extra_fields`` container carrying GraphTraj's namespace.

    ``project_id`` is the Harness Project Root on every Runtime: the project that
    owns the archive, never a Worktree or the tool's data root. A Session's own
    working directory is the header's ``cwd``. Archives already written keep the
    value they were created with, since a header is written once.

    Other namespaces in ``extra_fields`` are kept unchanged; GraphTraj's own
    association replaces any ``graphtraj`` entry a caller supplied.

    Examples
    --------
    >>> graphtraj_fields('/project', 'agent-1', ['42'])
    {'graphtraj': {'version': 1, 'projectId': '/project', 'agentId': 'agent-1', 'taskIds': ['42']}}
    """
    return {**dict(extra_fields or {}),
            'graphtraj': {'version': EXTRA_FIELDS_VERSION, 'projectId': project_id,
                          'agentId': agent_id, 'taskIds': list(task_ids)}}


def mapped_task_ids(directory: Path) -> list[str]:
    """Return the Task a Runner execution directory's ``mapping.yml`` names, if any."""
    import yaml

    mapping_file = directory / 'mapping.yml'
    mapping = yaml.safe_load(mapping_file.read_text()) if mapping_file.is_file() else None
    return [mapping['task_id']] if isinstance(mapping, dict) and mapping.get('task_id') else []


def _list_agent_children(sessions: Mapping[str, Any], agents: Mapping[str, Any]) -> None:
    """Name each Session's visible agents-tool children in its ``task_sessions`` node.

    A Task member's ``agents`` children record the member's alias as their
    ``parent``. Its node lists their Agent references after its Session
    aliases, and their status is the matching node of ``agents``.
    """
    under: dict[str, list[str]] = {}
    pending = list(agents.get("agents") or [])
    while pending:
        node = pending.pop()
        if isinstance(node, Mapping):
            pending.extend(node.get("children") or [])
            if isinstance(node.get("parent"), str) and isinstance(node.get("agent"), str):
                under.setdefault(node["parent"], []).append(node["agent"])
    for node in sessions.get("agents") or []:
        if isinstance(node, dict) and node.get("alias") in under:
            node["children"] = [*node.get("children", []),
                                *sorted(set(under[node["alias"]]) - set(node.get("children", [])))]


class GraphTrajAgents:
    """Run ``agents`` actions through the core, keeping Task member controls.

    ``root`` is the trusted project location supplied by the host and
    ``cwd`` the working directory new Agents run in, except that a Task
    member's child runs in the member's Worktree. At first use GraphTraj
    turns normalized Session archiving on through the tool's public
    configuration, keeping any explicit choice already made.
    """

    def __init__(self, root: Path, cwd: Path | None = None) -> None:
        """Bind the project, the core data root and the Adapter driver."""
        from graphtraj.configuration.project_configuration import runner_directory
        from graphtraj.execution.agent_driver import SUPPORTED_RUNTIMES, AdapterDriver
        from graphtraj.execution.main_continuity import MainRoots

        self.root   = root
        driver      = AdapterDriver(root, cwd or root)
        self.driver = driver
        # Every verified Main continues the roots of the project's Main, whose
        # claims live in the project's current Runner directory.
        self.control = AgentControl(swarm_root(root), {name: driver for name in SUPPORTED_RUNTIMES},
                                    roots=MainRoots(runner_directory(root)),
                                    event_receiver=self._main_notice, request_notices="decisions",
                                    session_reads=self._project_reads)
        default_config(swarm_root(root), save_normalized_sessions=True)

    def _main_notice(self, notice: dict) -> bool | str:
        """Queue a Main-created root Agent's end or question for the Main now in control.

        The core calls this for an end its parent must handle and for a new
        ``ask_parent`` request, whose body never holds the question. The notice
        takes the same Runtime Adapter path as a Task member's, so it follows
        Main continuity and is shown once. A Main host with a push channel
        (Codex) receives the parent event itself. wait/status always show the
        body; an end the parent was waiting on is returned by that wait and
        never reaches this receiver (477).

        A Task member's Runner-driven execution binds no native receiver, so
        the end of a child it created with the subagents tool also arrives here.
        A ``failed`` or ``interrupted`` end, and a ``completed`` round with the
        child's final answer, is sent to the member's Session as a system
        notice (``notify_member_of_child_end``). The core calls this only for
        an end the parent must handle: a completed round of a child that still
        has running members is recorded, not pushed, and repeated ends do not
        call it twice. Any other notice of a child with a parent is not
        delivered (``False``).
        """
        from graphtraj.configuration.project_configuration import runner_directory
        from graphtraj.execution.main_continuity import QUEUED_RUNTIMES, current_main, recorded_by_main, route_notice
        from graphtraj.execution.task_agents import notify_member_of_child_end
        from graphtraj.runtimes.runtime_adapter import select_runtime_adapter

        if notice['parent'] is not None:
            if self._member_alias(notice['agent']) is not None:
                # A Task member's own end reaches its parent through the Runner;
                # only a reconciled end of its core record (451) arrives here.
                return False
            member = self._member_parent(notice['parent'])
            if member is None or notice['outcome'] not in {'completed', 'failed', 'interrupted'}:
                return False
            if (notice.get('error') or {}).get('code') == 'owner-exited':
                return self._reconciled_member_notice(member, notice)
            return self._member_end(member, notice)
        runner = runner_directory(self.root)
        current = current_main(runner)
        if current is None or not recorded_by_main(runner, notice['creator']):
            return False
        if (notice['outcome'] in {'completed', 'failed', 'interrupted'}
                and not AgentControl(swarm_root(self.root), {}).take_push(notice)):
            return True  # the Main's own wait returned it (477)
        address = route_notice(runner, {**current['connection'], 'runtime': current['runtime'],
                                        'session': current['session']})
        message = notice['body'] or (notice.get('error') or {}).get('message') or notice['outcome']
        adapter = select_runtime_adapter(current['runtime'])
        if current['runtime'] not in QUEUED_RUNTIMES:
            # A push host accepts the parent event of a Task member's notice.
            try:
                adapter.send_host_event(address, {'source': 'graphtraj', 'alias': notice['agent'],
                                                  'event': notice['outcome'], 'message': message,
                                                  **({'execution': notice['execution']}
                                                     if notice.get('execution') else {})})
            except RuntimeAdapterError as error:
                if error.code == 'delivery-unconfirmed':
                    return 'unconfirmed'
                raise
            return True
        adapter.send_host_event(address, {
            'source': 'agents', 'alias': notice['agent'], 'event': notice['outcome'],
            'message': message, 'execution': notice['execution'],
            **({'request_id': notice['request']} if notice.get('request') is not None else {})})
        return 'queued'

    # It takes each end's push itself (take_push), after holding a running member's (477).
    _main_notice.defers_push = True

    def operate(self, action: str, arguments: Mapping[str, Any], binding: Binding) -> Outcome:
        """Perform one validated action; an end a Main's wait/status shows is not pushed again."""
        from graphtraj.configuration.project_configuration import runner_directory
        from graphtraj.execution.main_continuity import QUEUED_RUNTIMES, acknowledge_ends, shown_ends

        outcome = self._operate_action(action, arguments, binding)
        caller = binding.caller
        if (action in {"wait", "status"} and arguments.get("agent") is not None and not outcome.failed
                and caller.agent is None and caller.runtime in QUEUED_RUNTIMES and caller.session):
            acknowledge_ends(runner_directory(self.root), caller.runtime, caller.session,
                             shown_ends(outcome.result))
        return outcome

    def _operate_action(self, action: str, arguments: Mapping[str, Any], binding: Binding) -> Outcome:
        """Perform one validated action, translating GraphTraj rejections."""
        agent = arguments.get("agent")
        try:
            if action == "ask_parent":
                return self._ask_parent(arguments, binding.caller)
            if action == "session_read":
                return self.control.operate(action, self._member_session(arguments), binding)
            if action == "models":
                # GraphTraj's choices are project roles, not the core's config.yml connections (614).
                from graphtraj.execution.agent_driver import role_models

                return Outcome(role_models(self.root, arguments["runtime"], arguments.get("provider")))
            member = self._member_alias(agent)
            core = member is None and (action == "create" or (agent or "").startswith(AGENT_PREFIX))
            if not core and action not in {"status", "wait"} and binding.caller.agent is None:
                # A continued Main controls no Task member either.
                self.control.roots.require_control(binding.caller)
            if member is not None:
                # A Task member's core reference uses its existing Session controls.
                outcome = self._operate(action, {**arguments, "agent": member}, binding.caller)
                return Outcome(outcome.result, agent=agent, session=outcome.session,
                               execution=outcome.execution, failed=outcome.failed)
            if action == "create" or (agent or "").startswith(AGENT_PREFIX):
                if arguments.get("reports_only"):
                    raise AgentsError("invalid-input", "request.reports_only: only for a Task member")
                if action == "create":
                    arguments = self._role_for_provider(self._member_workspace(arguments, binding.caller))
                return self.control.operate(action, arguments, binding)
            if action == "status" and agent is None:
                return self._hierarchy(binding)
            return self._operate(action, arguments, binding.caller)
        except (RunnerError, RuntimeAdapterError) as error:
            message = error.message
            if error.code == "alias-not-found" and agent is not None:
                message += " " + self.control.reference_hint(agent, binding.caller)
            raise AgentsError(error.code, message) from None
        except ValueError as error:
            raise AgentsError("invalid-input", str(error)) from None

    def _project_reads(self, caller: Caller, header: dict | None) -> bool:
        """Let any verified project caller read every Session archived in this project.

        Main (bound with its native Session), a Task member with a current
        Runner mapping and an Agent recorded in the project's data root are
        verified; anyone else is ``authority-denied``. Task members' Sessions
        are archived in the same data root, so they are readable too.
        """
        from graphtraj.execution.runner_status import read_alias_mapping
        from graphtraj.workspace.runner_project import discover_runner_directory

        if caller.agent is None:
            verified = caller.session is not None
        elif caller.agent.startswith(AGENT_PREFIX):
            verified = self.control.registration(caller.agent) is not None
        else:
            try:
                read_alias_mapping(discover_runner_directory(self.root), caller.agent)
                verified = True
            except RunnerError:
                verified = False
        if not verified:
            raise AgentsError("authority-denied", "Project reads require a verified project caller.")
        return header is not None

    def _member_session(self, arguments: Mapping[str, Any]) -> Mapping[str, Any]:
        """Name a Task member's Session instead of the member, whose Session the Runner records.

        ``agent`` may be the member's Runner alias or its core reference. A
        reference that is not a member stays as it is; an alias without a
        recorded Session is passed on as a Session reference that matches none.
        """
        agent = arguments.get("agent")
        if agent is None:
            return arguments
        alias = self._member_alias(agent) if agent.startswith(AGENT_PREFIX) else agent
        if alias is None:
            return arguments
        rest = {name: value for name, value in arguments.items() if name != "agent"}
        return {**rest, "session": self._references(alias)[0] or alias}

    def _member_workspace(self, arguments: Mapping[str, Any], caller: Caller) -> Mapping[str, Any]:
        """Assign a Task member's new child the member's Worktree unless it names a workspace.

        As the ``create`` argument it passes the driver's check and is recorded
        by the core, so the child's own children inherit it.
        """
        from graphtraj.execution.agent_driver import member_worktree

        if arguments.get("workspace") is not None or caller.agent is None:
            return arguments
        worktree = member_worktree(self.root, caller.agent)
        return arguments if worktree is None else {**arguments, "workspace": str(worktree)}

    def _role_for_provider(self, arguments: Mapping[str, Any]) -> Mapping[str, Any]:
        """Turn ``create``'s ``provider`` into the role (``configuration``) that uses it.

        GraphTraj's choices are project roles, not the core's ``config.yml``
        connections, so the provider selects among roles whose catalog
        connection declares it.
        """
        from graphtraj.execution.agent_driver import select_role

        provider = arguments.get("provider")
        if provider is None:
            return arguments
        name, _ = select_role(self.root, arguments["runtime"], arguments.get("configuration"), provider)
        rest = {field: value for field, value in arguments.items() if field != "provider"}
        return {**rest, "configuration": name}

    def _ask_parent(self, arguments: Mapping[str, Any], caller: Caller) -> Outcome:
        """Ask the caller's own direct parent for a decision or resources.

        A core Agent, or a caller without an Agent reference (refused), goes to
        the core as it is. A Task member asks as its core Agent, which its
        Worker owns, and its parent reads and answers the request through the
        member's ordinary ``requests`` and ``reply``. An answer is information
        for the member; it changes no budget, Round or permission.
        """
        from graphtraj.execution.runner_status import read_alias_mapping
        from graphtraj.execution.task_agents import TASK_HOST, notify_parent_of_decision
        from graphtraj.workspace.runner_project import discover_runner_directory

        question = (arguments["kind"], arguments["question"], arguments["timeout_seconds"])
        if caller.agent is None or caller.agent.startswith(AGENT_PREFIX):
            return self.control.ask_parent(caller, *question)
        try:
            mapping, directory = read_alias_mapping(discover_runner_directory(self.root), caller.agent)
        except RunnerError as error:
            raise AgentsError("authority-denied", f"This caller is not a Task member: {error.message}") from None
        reference = mapping.get("agent")
        if self._member_alias(reference) != caller.agent:
            raise unavailable("ask_parent", "this Task member has no core Agent record")
        control = AgentControl(swarm_root(self.root), {}, request_notices=True, event_receiver=(
            lambda notice: notify_parent_of_decision(directory, mapping, notice)))
        return control.ask_parent(Caller(TASK_HOST, reference), *question)

    def _reconciled_member_notice(self, member: str, notice: dict) -> bool | str:
        """Deliver a reconciled end (owner-exited) to a running member; hold it otherwise.

        Only the core's reconciliation writes ``owner-exited``, and its notice
        names that error. A member whose execution runs now gets it queued into
        that turn; a failed push is held. A member that is not running holds it
        with no Runner call, so a read never starts or resumes a member: the
        core claims the held end again at the next read with a receiver, such
        as the member's own Worker sweep when it next runs. A retired member,
        whose record the Runner no longer maps, gets nothing (``False``).
        """
        from graphtraj.configuration.project_configuration import runner_directory
        from graphtraj.execution import runner_status
        from graphtraj.execution.task_agents import notify_member_of_child_end

        try:
            mapping, directory = runner_status.read_alias_mapping(runner_directory(self.root), member)
        except (RunnerError, OSError, ValueError, KeyError, TypeError):
            return False
        # A retired record keeps only session.yml (its retirement mapping), or is moved away.
        if mapping.get('retire_status') == 'retired' or not (directory / 'mapping.yml').is_file():
            return False
        try:
            # Observation only: an abnormal member is not answered (stopped) by a read.
            running = runner_status._status_session(
                mapping, directory, member, respond_to_abnormal=False)['activity'] == 'running'
        except Exception:
            running = False
        if not running:
            return 'held'
        return True if notify_member_of_child_end(self.root, member, notice) else 'held'

    def reconcile_children(self, parents: set[str]) -> None:
        """Find the lost-owner ends of the Agents whose parent is in ``parents``.

        Taking each record's lock ends an execution whose owner and Runtime are
        gone (``owner-exited``), and this control, which has a receiver,
        delivers that end once (PUBLIC_API section 4). A record that cannot be
        read is skipped until the next call.
        """
        for path in sorted((swarm_root(self.root) / "control" / "agents").glob(AGENT_PREFIX + "*.json")):
            registration = self.control.registration(path.stem)
            if registration is None or registration["parent"] not in parents:
                continue
            try:
                # A read under the record lock; the lock is what reconciles.
                self.control.unconfirmed_ends(path.stem)
            except (AgentsError, OSError, ValueError):
                continue

    def _member_end(self, member: str, notice: dict) -> bool | str:
        """Send a child's end to its member: at once when idle, else held off this thread.

        A model calls ``wait`` some seconds after ``create``, so a quick child
        ends first. While the member's turn runs the end is held by a daemon
        thread (``'deferred'``: the reporting thread returns at once) until
        the member's own ``wait`` takes it, or its turn ends, its Worker is
        gone, or ``MEMBER_HOLD_MAX_SECONDS`` passed; then it is sent once
        (477). A process that exits while holding leaves ``push_holder`` dead,
        and the next read with a receiver pushes the end once.
        """
        from graphtraj.execution.task_agents import notify_member_of_child_end

        control = AgentControl(swarm_root(self.root), {})
        directory = self._member_directory(member)
        # An end with no push_deferred (a recovered one, _claim_lost) is never held again.
        if directory is None or _member_idle(directory) or not control.push_deferred(notice):
            if not control.take_push(notice):
                return True  # the member's own wait returned it
            return notify_member_of_child_end(self.root, member, notice)
        thread = threading.Thread(target=self._hold_member_end, args=(member, notice, directory, control),
                                  name=f"member-hold-{notice['agent']}", daemon=True)
        with _HOLDS_LOCK:
            # Started before join_holds can list it: an unstarted thread cannot be joined (494).
            _HOLDS.append(thread)
            thread.start()
        return 'deferred'

    def _hold_member_end(self, member: str, notice: dict, directory: Path, control: AgentControl) -> None:
        """Hold one end until it is taken, the turn ends, the Worker is gone or the bound passes; send once."""
        from graphtraj.execution.task_agents import notify_member_of_child_end

        deadline = time.monotonic() + MEMBER_HOLD_MAX_SECONDS
        while not _member_idle(directory) and time.monotonic() < deadline:
            if not control.push_deferred(notice):
                return  # the member's own wait took it
            time.sleep(MEMBER_HOLD_POLL_SECONDS)
        if not control.take_push(notice):
            return
        try:
            delivered = notify_member_of_child_end(self.root, member, notice)
        except Exception:
            delivered = False
        control.finish_push(notice, 'delivered' if delivered else 'unavailable')

    def _member_directory(self, member: str) -> Path | None:
        """The member's Runner Session directory, or ``None`` when it cannot be read."""
        from graphtraj.configuration.project_configuration import runner_directory
        from graphtraj.execution.runner_status import read_alias_mapping

        try:
            return read_alias_mapping(runner_directory(self.root), member)[1]
        except Exception:
            return None

    def _member_parent(self, parent: str) -> str | None:
        """Return the Task member alias a child's recorded parent names, if any.

        A member's agents-tool call binds its Runner alias, so its children
        record that alias; a parent recorded as the member's core Agent
        reference names the same member.
        """
        from graphtraj.configuration.project_configuration import runner_directory
        from graphtraj.execution.runner_status import read_alias_mapping

        if parent.startswith(AGENT_PREFIX):
            return self._member_alias(parent)
        try:
            read_alias_mapping(runner_directory(self.root), parent)
        except (RunnerError, OSError, ValueError, KeyError, TypeError):
            return None
        return parent

    def _member_alias(self, agent: str | None) -> str | None:
        """Return the Runner alias a Task member's core Agent record retains."""
        return member_alias(self.root, agent)

    def _hierarchy(self, binding: Binding) -> Outcome:
        """Return the caller's own Agents and its real Task member hierarchy.

        A Task member caller adds the Sessions recorded under it; each
        ``task_sessions`` node also lists the Agent references of its
        visible ``agents`` children (``_list_agent_children``). A native
        Main adds the top-level Sessions it dispatched, as recorded by their
        ``parent_connection``, with their subtrees. Each in-scope node keeps
        its own error. Unrelated history is never scanned into this view;
        current Task membership is ``tasks`` task_members.
        """
        from graphtraj.execution.runner_status import one_retained_scan, status_tree

        with one_retained_scan():
            return self._hierarchy_view(binding, status_tree)

    def _hierarchy_view(self, binding: Binding, status_tree: Any) -> Outcome:
        """Build ``_hierarchy`` with retained records read from one shared scan."""
        agents = self.control.operate("status", {}, binding)
        caller = binding.caller
        if (caller.agent or "").startswith(AGENT_PREFIX):
            return agents
        if caller.agent is None:
            if caller.session is None or caller.runtime is None:
                return agents
            sessions = status_tree(self.root, owner_connection={
                "runtime": caller.runtime, "session": caller.session},
                current_members=self._current_members())
        else:
            sessions = status_tree(self.root)
        _list_agent_children(sessions.document, agents.result)
        return Outcome(_preview({**agents.result, "task_sessions": sessions.document}),
                       failed=not sessions.succeeded)

    def _current_members(self) -> set[str]:
        """Return the current seat holders of each unfinished Task's current Team.

        Replaced, handed-over and retired seats stay readable by explicit
        alias, as ``tasks`` task_members with a summary shows them.
        """
        from graphtraj.configuration.project_configuration import load_project_configuration
        from graphtraj.execution.desktop_activity import _task_aliases, registration_order
        from graphtraj.graph.task_graph import _load_states
        from graphtraj.workspace.runner_project import discover_runner_directory

        state = load_project_configuration(self.root).state
        runner = discover_runner_directory(self.root)
        states = _load_states(state / "tasks") if (state / "tasks").is_dir() else {}
        order = registration_order(state) if states else {}
        members: set[str] = set()
        for directory, task in states.values():
            if task.get("status") != "integrated" and task.get("disposition", "active") == "active":
                members |= _task_aliases(directory, task, runner, order)[1]
        return members

    def _operate(self, action: str, arguments: Mapping[str, Any], caller: Caller) -> Outcome:
        """Dispatch a Task member alias to its existing native Session control.

        ``caller`` is the verified caller; a confirmation receipt records it.
        """
        from graphtraj.execution.runner_control import (
            continue_member,
            interrupt_session,
            pending_requests,
            reply_to_request,
        )
        from graphtraj.execution.runner_retirement import retire_session
        from graphtraj.execution.runner_status import status_aliases

        agent = arguments["agent"]

        # References are read before the action because retirement moves the
        # record; they are returned only when the action itself succeeds.
        session, execution = self._references(agent)
        failed = False
        if action == "status":
            response = status_aliases([agent], self.root)
            result, failed = response.document, not response.succeeded
            # A summary-only native caller gets the same references in the
            # envelope as in its status view, not the unrestricted mapping.
            visible = next(iter(result.get('aliases', [])), {})
            session, execution = visible.get('session'), visible.get('execution_id')
        elif action in {"send", "resume"}:
            message = arguments.get("message")
            if message is None:
                raise AgentsError("invalid-input", f"request.message: required to {action} a Task member")
            result = continue_member(agent, message, self.root,
                                     reports_only=arguments.get("reports_only") is True)
        elif action == "wait":
            result, failed = self._wait(agent, arguments["timeout_seconds"])
        elif action == "interrupt":
            result = interrupt_session(agent, self.root, ordinary=True)
            if any(member.get("alias") == agent and member.get("interrupt_status") == "stopped"
                   for member in result.get("members", [])):
                result = {**result, **self._confirm_member_end(agent, caller)}
        elif action == "requests":
            result = pending_requests(agent, self.root, execution_id=arguments.get("execution"))
        elif action == "reply":
            if caller.agent == agent and self._own_decision(agent, arguments["request"]):
                raise AgentsError("authority-denied", "Only the direct parent can answer a request to it.")
            result = reply_to_request(agent, arguments["request"], arguments["response"], self.root)
        else:
            result = retire_session(agent, self.root)
        return Outcome(result, agent=agent, session=session, execution=execution, failed=failed)

    def _own_decision(self, alias: str, request: Mapping[str, Any]) -> bool:
        """Whether ``request`` names an ``ask_parent`` request of the member itself.

        The pending record decides, not the caller's copy of the request.
        """
        from graphtraj.execution.runner_control import pending_requests

        return any(item.get("method") == DECISION_METHOD and item.get("request_token") == request.get("request_token")
                   for item in pending_requests(alias, self.root)["requests"])

    def _confirm_member_end(self, alias: str, caller: Caller) -> dict:
        """Confirm unconfirmed ends of a stopped Task member's core executions.

        The Runner's interrupt admits any ancestor, but only the member's
        direct parent, or Main and the user for a top-level member, may confirm
        (``is_direct_owner``); another caller is refused like the core path and
        nothing is written. The core then rechecks each recorded process under
        the member's recorded parent, as the Worker records it
        (``begin_task_agent``), and the receipt records the verified caller.
        Returns the confirmed executions, an error document when one cannot be
        verified, or nothing when no end needs confirming.
        """
        from graphtraj.execution.runner_status import caller_alias, is_direct_owner, read_alias_mapping
        from graphtraj.execution.task_agents import TASK_HOST
        from graphtraj.workspace.runner_project import discover_runner_directory

        runner = discover_runner_directory(self.root)
        mapping = read_alias_mapping(runner, alias)[0]
        reference = mapping.get("agent")
        if (not isinstance(reference, str) or self._member_alias(reference) != alias
                or not self.control.unconfirmed_ends(reference)):
            return {}
        if not is_direct_owner(caller_alias(runner), mapping):
            raise AgentsError("authority-denied", "Only the direct parent can confirm an Agent's ended execution.")
        parent = AgentControl(swarm_root(self.root), {}).registration(reference)["parent"]
        by = {"host": caller.host, "agent": caller.agent, "session": caller.session}
        try:
            confirmed = self.control.confirm_ended(reference, Caller(TASK_HOST, parent),
                                                   by=by).result["termination_confirmed"]
        except AgentsError as error:
            return {"termination_confirmation_error": {"code": error.code, "message": error.message}}
        return {"termination_confirmed": confirmed}

    def _wait(self, agent: str, timeout_seconds: float) -> tuple[dict, bool]:
        """Wait at most ``timeout_seconds`` for an idle member or a pending request.

        While it waits, and briefly after it returns, the member's end is shown
        by this wait, so the Runner keeps that end notice in the records
        instead of also sending it to the waiting parent.
        """
        from graphtraj.execution.runner_control import AWAIT_GRACE_SECONDS, mark_awaited, pending_requests
        from graphtraj.execution.runner_status import read_alias_mapping, status_aliases
        from graphtraj.workspace.runner_project import discover_runner_directory

        try:
            mapping, directory = read_alias_mapping(discover_runner_directory(self.root), agent)
        except RunnerError:
            mapping, directory = {}, None
        execution = mapping.get("execution_id")
        if directory is not None:
            mark_awaited(directory, execution, time.time() + timeout_seconds + AWAIT_GRACE_SECONDS)
        try:
            result, failed = self._wait_idle(agent, timeout_seconds, pending_requests, status_aliases)
        except CallCancelled:
            if directory is not None:
                # No one reads this wait any more, so its parent gets the end notice.
                mark_awaited(directory, None, 0)
            raise
        if directory is not None:
            # Only the execution this wait returned stays covered, and briefly.
            returned = result.get("execution_id") if result.get("activity") == "idle" else execution
            mark_awaited(directory, returned, time.time() + AWAIT_GRACE_SECONDS)
        return result, failed

    def _wait_idle(self, agent: str, timeout_seconds: float, pending_requests: Callable,
                   status_aliases: Callable) -> tuple[dict, bool]:
        """Poll the member until it is idle, has a pending request or the wait ends."""
        deadline = time.monotonic() + timeout_seconds
        while True:
            response = status_aliases([agent], self.root)
            status   = response.document.get("aliases", [{}])[0]
            if not response.succeeded:
                return response.document, True
            if status.get("activity") == "idle":
                return {**status, "timed_out": False}, False
            if pending_requests(agent, self.root).get("requests"):
                return {**status, "timed_out": False}, False
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return {**status, "timed_out": True}, False
            pause(min(WAIT_INTERVAL_SECONDS, remaining))

    def _references(self, agent: str) -> tuple[str | None, str | None]:
        """Return the target's native Session and current execution, if mapped.

        An allocation that has not produced a Session mapping yet has neither
        reference; the action itself still decides whether it may proceed.
        """
        from graphtraj.execution.runner_status import read_alias_mapping
        from graphtraj.workspace.runner_project import discover_runner_directory

        try:
            mapping, _ = read_alias_mapping(discover_runner_directory(self.root), agent)
        except RunnerError:
            return None, None
        return mapping.get("session"), mapping.get("execution_id")


def agents_callback(
    root: Path,
    caller: Caller,
    cwd: Path | None = None,
) -> Callable[[Any], AgentsResult]:
    """Return the ``agents`` function bound to GraphTraj and a verified caller."""
    backend = GraphTrajAgents(root, cwd)
    archive = configured_archive(root)
    return bind(backend, caller, archive=archive)


def run_agents_feature(arguments: Mapping[str, Any], *, cwd: Path | None = None) -> Any:
    """Serve ``agents`` as a gateway feature for CLI, MCP and local tool hosts.

    The caller is the identity the existing binding already resolves for this
    call (native callback scope, calling process tree, or a verified native
    Main Session), never an argument. A call with no verified identity is
    refused rather than sharing one anonymous root scope with other callers.
    New Agents run in the call's working directory; a Task member's in its Worktree.
    """
    from graphtraj.execution.runner_models import RunnerError
    from graphtraj.execution.runner_status import NativeCaller, caller_alias, runtime_caller_is_bound
    from graphtraj.interfaces.tools import ToolResult
    from graphtraj.workspace.runner_project import discover_project_root, discover_runner_directory

    working = cwd or Path.cwd()
    root    = discover_project_root(working)
    runner  = discover_runner_directory(root)
    try:
        alias = caller_alias(runner)
    except RunnerError as error:
        if arguments.get('action') != 'status':
            raise
        # A status query keeps its structured caller verification failure:
        # which stage failed for which requested Agent, never transport detail.
        agent = arguments.get('agent')
        return ToolResult({'action': 'status', 'error': error.as_document(), 'diagnostic': {
            'feature': 'alias_status', 'stage': 'caller_identity',
            'requested_aliases': [agent] if isinstance(agent, str) else None,
            'native_error_code': error.code,
        }}, failed=True)
    caller  = None
    if alias is None and not runtime_caller_is_bound():
        from graphtraj.runtimes.runtime_adapter import current_host_connection

        # caller_alias has already verified the native association. Its None
        # means Main for a bound external root, but human CLI has no connection.
        connection = current_host_connection()
        if connection is not None:
            caller = Caller('graphtraj-gateway', None, session=connection['session'],
                            runtime=connection['runtime'])
    if isinstance(alias, NativeCaller) and alias.connection['runtime'] == 'codex':
        from graphtraj.runtimes.codex.session_entry import owns_native_root

        if owns_native_root(runner, alias.connection):
            caller = Caller('graphtraj-gateway', None, session=str(alias), runtime='codex')
        elif arguments.get('action') != 'status':
            return ToolResult({'error': {'code': 'authority-denied',
                                        'message': 'Native helpers have read-only subagents access.'}}, failed=True)
    if alias is None and caller is None:
        return ToolResult({"action": arguments.get("action"), "error": {
            "code":    "authority-unavailable",
            "message": "subagents needs a verified caller: a managed Session or a verified native "
                       "Main Session. This call has neither.",
        }}, failed=True)
    if caller is None:
        caller = Caller("graphtraj-gateway", str(alias))
    result = agents_callback(root, caller, working)(dict(arguments))
    return ToolResult(result.document, failed=result.failed)
