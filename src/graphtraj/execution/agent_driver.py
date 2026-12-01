"""Run existing Runtime Adapters' native executions for the ``agents`` core.

:class:`AdapterDriver` is GraphTraj's :class:`graftling.RuntimeDriver`. It
resolves Runtime settings from the project's configured role presets, then
runs the Adapter's ``managed_execution`` owner (``RuntimeTurn``) on a thread
of the calling host process. No Task, Team, Round, role_tree, Worldline,
budget or report is read or required.

The thread is non-daemon, so a one-shot host such as the CLI stays alive
until its Agent's execution ends; a long-lived host (MCP server, Runtime
Worker) keeps serving other calls meanwhile.
"""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path
from typing import Any, Mapping

from graftling import AgentControl, AgentsError, AgentsResult, Caller, Run, within_workspace

from graphtraj.runtimes.runtime_adapter import (
    RuntimeAdapterError,
    RuntimeTurn,
    runtime_process_owner,
    select_runtime_adapter,
)


# Runtime owners with Task-free host bindings.
SUPPORTED_RUNTIMES = frozenset({"antigravity", "claude", "codex", "dsh", "pi"})

# Native owners of this process's running executions, by core execution ID.
_TURNS: dict[str, RuntimeTurn] = {}
_TURNS_LOCK = threading.Lock()


def _native_error(error: RuntimeAdapterError) -> AgentsError:
    """Keep the Adapter's own code and message for the caller."""
    return AgentsError(error.code, error.message)


def apply_child_tools(runtime: str, request: dict, tools: Mapping[str, Any]) -> None:
    """Apply a create's ``tools``/``disallowed_tools`` (551) to a child's launch request.

    Omitted at create, the child keeps the host's own tool settings. Claude
    takes them as native flags (``ClaudeExecution.tool_arguments``); Codex
    maps what it can express (``graftling.codex.apply_tools``). Pi
    takes ``--tools``/``--exclude-tools`` and asks the parent before a
    built-in beyond the host's settings; DSH chooses installed agent-preset
    tool rows and refuses enabling a host-disabled one.
    """
    if runtime == 'claude':
        request['tools'] = tools['tools']
        request['disallowed_tools'] = list(tools['disallowed_tools'])
    elif runtime == 'codex':
        from graftling.codex import apply_tools
        from graphtraj.interfaces.task_free import TASK_FREE_TOOL_NAMES
        from graphtraj.runtimes.codex.managed_session import CodexManagedExecution

        # The child's own agents/tasks are never mapped or refused here: a disallowed
        # one is dropped at start (CodexDriver, from the settings' disallowed_tools).
        apply_tools(request['session_parameters']['config'], tools,
                    own_server=CodexManagedExecution.mcp_server, own_tools=TASK_FREE_TOOL_NAMES)
    elif runtime == 'pi':
        # Pi's --tools / --exclude-tools; a built-in beyond the host's settings asks the parent first.
        # An entry Pi provably does not know refuses the create; the child's own tools are mcp__graphtraj__*.
        from graftling.pi import apply_tools
        from graphtraj.runtimes.pi.managed_session import PiManagedExecution

        apply_tools(request, tools, own_server=PiManagedExecution.mcp_server)
    elif runtime == 'dsh':
        # DSH agent-preset tool rows; unknown -> unavailable, a host-disabled row -> authorization-required.
        from graftling.dsh import apply_tools

        apply_tools(request, tools)
    else:
        raise AgentsError('unavailable', f'Setting a child\'s tools is not available for {runtime!r} yet.')


def report_unverified_tools(run: Run) -> None:
    """Tell the parent which create tool entries the Pi child's Runtime could not check before start (551).

    Pi resolves extension tools only at start, so with host extensions loaded an unknown name cannot be
    refused at create (graftling.pi.apply_tools). It is not ignored either: it becomes the
    child's ``tool_check`` (``unverified``), which agents ``status`` reports, as Claude's unapplied entries do.
    """
    unverified = (run.settings.get('adapter_request') or {}).get('unverified_tools')
    if unverified:
        run.events.process(tool_check={'unverified': list(unverified)})


def _git_common_directory(cwd: Path) -> Path:
    """Return the Git common directory of ``cwd``, or ``cwd/.git`` outside Git."""
    try:
        output = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            cwd=cwd, capture_output=True, text=True, check=True, timeout=10,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return cwd / ".git"
    return Path(output)


def member_worktree(root: Path, alias: str) -> Path | None:
    """Return Task member ``alias``'s Worktree, or ``None`` for any other identity.

    The Runner alias form is what identifies a member: a native Session or
    helper identity, which also reaches ``create``, never has it. A member whose
    record cannot be read or whose Worktree is gone is refused, because its
    child must not fall back to a wider directory.
    """
    from graphtraj.execution.runner_models import RunnerError
    from graphtraj.execution.runner_status import ALIAS, read_alias_mapping
    from graphtraj.workspace.runner_project import discover_runner_directory

    if not ALIAS.fullmatch(alias):
        return None
    try:
        worktree = Path(read_alias_mapping(discover_runner_directory(root), alias)[0]["worktree_path"])
    except RunnerError as error:
        raise AgentsError("workspace-denied", f"Task member {alias!r} cannot start a child: "
                                              f"{error.message}") from None
    if not worktree.is_dir():
        raise AgentsError("workspace-denied", f"Task member {alias!r} cannot start a child: "
                                              f"its recorded Worktree {worktree} is not a directory.")
    return worktree


def select_role(
    root: Path,
    runtime: str,
    configuration: str | None = None,
    provider: str | None = None,
) -> tuple[str, Any]:
    """Return the name and resolved preset of the role a ``create`` runs.

    An explicit ``configuration`` selects an existing preset, not an identity.
    Otherwise a preset named after the Runtime wins, or exactly one preset must
    use that Runtime. ``provider`` (``create``'s, 609) keeps only roles that
    select a catalog connection of that provider (``runtime/provider/model``);
    a configuration must be one of them. Inline roles declare no provider.

    Raises
    ------
    AgentsError
        ``invalid-config`` for an unusable or ambiguous configuration, and
        ``invalid-provider`` when no candidate role uses ``provider``.
    """
    from graphtraj.configuration.project_roles import ProjectRolesError, load_project_roles, resolve_preset

    try:
        roles = load_project_roles(root)
        if configuration is not None:
            name   = roles.resolve(configuration)
            preset = resolve_preset(roles.presets[name])
            if preset.runtime != runtime:
                raise AgentsError('invalid-config',
                                  f"Configuration {configuration!r} uses {preset.runtime!r}, not {runtime!r}.")
            if provider is not None and preset.runtime_provider != provider:
                raise AgentsError('invalid-provider', f"provider {provider!r} contradicts configuration "
                                                      f"{configuration!r}, whose provider is "
                                                      f"{preset.runtime_provider!r}.")
            return name, preset
    except ProjectRolesError as error:
        raise AgentsError('invalid-config', str(error)) from None

    presets = _candidates(root, runtime)
    matches = _with_provider(runtime, presets, provider)
    name = runtime if runtime in matches else matches[0] if len(matches) == 1 else None
    if name is None:
        raise AgentsError("invalid-config", f"Configure one role named {runtime!r} or exactly one "
                                            f"role using it; found {matches or 'none'}.")
    return name, presets[name]


def _candidates(root: Path, runtime: str) -> dict[str, Any]:
    """Return the resolved roles ``create`` without a configuration chooses among for ``runtime``."""
    from graphtraj.configuration.project_roles import ProjectRolesError, load_project_roles, resolve_preset

    try:
        presets = {
            name: resolve_preset(preset)
            for name, preset in load_project_roles(root).presets.items()
            if runtime != 'pi' or preset.runtime == 'pi'
            or (preset.connection or '').startswith('pi/')
        }
    except ProjectRolesError as error:
        raise AgentsError('invalid-config', str(error)) from None
    return {name: presets[name] for name in sorted(presets) if presets[name].runtime == runtime}


def _with_provider(runtime: str, presets: Mapping[str, Any], provider: str | None) -> list[str]:
    """Keep the candidate role names whose catalog provider is ``provider``; ``invalid-provider`` for none."""
    matches = list(presets)
    if provider is not None:
        declared = sorted({presets[name].runtime_provider for name in matches} - {None})
        matches  = [name for name in matches if presets[name].runtime_provider == provider]
        if not matches:
            raise AgentsError('invalid-provider', f"No {runtime} role uses provider {provider!r}; "
                                                  f"roles use: {declared or 'none'}.")
    return matches


ROLE_MODELS_MESSAGE = (
    "The project roles create can select for this Runtime, grouped by each role's catalog provider: pass a "
    "model's configuration (or its provider) to create. This lists the roles' catalog choices, not the "
    "Runtime's native catalog; tasks runtime_connections discover lists a catalog entry's native models. "
    "api_key_env is a variable name; no key value is read.")


def role_models(root: Path, runtime: str, provider: str | None = None) -> dict:
    """List the roles ``create`` can select for ``runtime`` as models grouped by provider (614).

    Read only: the project roles and the user catalog are read; no native
    query, Agent, Session or network is used and no key value is read. The
    candidates and the ``invalid-provider`` refusal are :func:`select_role`'s.

    Returns
    -------
    dict
        ``{"runtime", "status", "models", "groups": [{"provider", "models"}],
        "message"}``; each model is ``{"id", "provider", "configuration",
        "connection", "api_key_env", "supported_efforts"}``. A role without a
        catalog provider is in the ``provider: None`` group.
    """
    from graphtraj.configuration.runtime_connections import read_catalog

    if runtime not in SUPPORTED_RUNTIMES:
        raise AgentsError("unsupported-runtime", f"No driver is available for Runtime {runtime!r}.")
    presets = _candidates(root, runtime)
    names   = _with_provider(runtime, presets, provider)
    catalog = read_catalog()[0] if any(presets[name].connection for name in names) else {}
    models  = []
    for name in names:
        preset = presets[name]
        entry  = {}
        if preset.connection:
            entry_runtime, entry_provider, entry_model = preset.connection.split('/')
            entry = catalog['runtimes'][entry_runtime]['providers'][entry_provider]['models'][entry_model]
        efforts = entry.get('supported_efforts')
        models.append({'id': entry.get('id', preset.model), 'provider': preset.runtime_provider,
                       'configuration': name, 'connection': preset.connection,
                       'api_key_env': preset.api_key_env,
                       'supported_efforts': list(efforts) if efforts is not None else None})
    groups: dict[Any, list[dict]] = {}
    for model in models:
        groups.setdefault(model['provider'], []).append(model)
    return {'runtime': runtime, 'status': 'available', 'models': models,
            'groups': [{'provider': key, 'models': members} for key, members in groups.items()],
            'message': ROLE_MODELS_MESSAGE}


class AdapterDriver:
    """Native execution through the selected Runtime's existing Adapter.

    Parameters
    ----------
    root
        Trusted Harness Project Root, used for role presets and the Adapter's
        existing project-level resources.
    cwd
        Working directory the host chose for new Agents; retained per Agent
        so continuations keep the native Runtime's location.
    """

    def __init__(self, root: Path, cwd: Path) -> None:
        """Bind the project and the host-chosen working directory."""
        self.root = Path(root)
        self.cwd  = Path(cwd)
        from graftling.antigravity import AntigravityDriver
        from graftling.codex import CodexDriver
        from graphtraj.runtimes.antigravity.child import AntigravityChildExecution
        from graphtraj.runtimes.codex.managed_session import CodexManagedExecution

        self.codex = CodexDriver(execution=CodexManagedExecution, extra_tools=self.child_tools)
        # Its start and later operations read each Run's own frozen request, so
        # one driver owns every antigravity execution of this process.
        self.antigravity = AntigravityDriver({}, execution=AntigravityChildExecution,
                                             extra_tools=self.child_tools)

    def child_tools(self, run: Run) -> list:
        """Return the tools a Task-free child gets beside ``subagents``: GraphTraj's ``tasks`` entry.

        It is bound to the child's own Agent ID, never to its parent's identity.
        """
        from graphtraj.interfaces.task_free import task_free_tools

        return task_free_tools(self.root, run.agent)

    def _ancestor_worktree(self, agent: str) -> Path | None:
        """Return the Worktree of the Task member ``agent`` descends from, if any."""
        from graphtraj.interfaces.agents import AGENT_PREFIX, swarm_root

        control = AgentControl(swarm_root(self.root), {})
        while agent.startswith(AGENT_PREFIX):
            registration = control.registration(agent)
            if registration is None or not isinstance(registration["parent"], str):
                return None
            agent = registration["parent"]
        return member_worktree(self.root, agent)

    def _own_directory(self, caller: Caller) -> Path:
        """Return the directory ``caller`` works in.

        A Task member's is its Worktree, and so is its descendants': the host
        may run elsewhere, such as in a subdirectory or at a project that does
        not contain the Worktree. Anyone else's is this host's.
        """
        from graphtraj.execution.runner_status import read_alias_mapping
        from graphtraj.interfaces.agents import AGENT_PREFIX
        from graphtraj.workspace.runner_project import discover_runner_directory

        if caller.agent is None:
            return self.cwd
        if caller.agent.startswith(AGENT_PREFIX):
            return self._ancestor_worktree(caller.agent) or self.cwd
        worktree = read_alias_mapping(discover_runner_directory(self.root), caller.agent)[0].get("worktree_path")
        if not isinstance(worktree, str) or not worktree:
            raise AgentsError("workspace-denied", f"Task member {caller.agent!r} has no recorded Worktree.")
        return Path(worktree)

    def prepare(self, runtime: str, caller: Caller, *, configuration: str | None = None,
                workspace: Path | None = None, tools: Mapping[str, Any] | None = None) -> dict:
        """Resolve the Runtime's role preset and freeze its launch settings.

        An explicit configuration selects an existing preset, not an identity.
        Otherwise a preset named after the Runtime wins, or exactly one preset
        must use that Runtime. Only the selected preset's resources are loaded.
        ``workspace`` replaces the working directory and must lie inside the
        caller's own; every other role setting stays.
        """
        from graphtraj.configuration.role_definitions import resolve_child_role

        if runtime not in SUPPORTED_RUNTIMES:
            raise AgentsError("unsupported-runtime", f"The Task-free driver does not run {runtime!r} yet.")
        cwd = self.cwd if workspace is None else within_workspace(workspace, self._own_directory(caller))
        name, preset = select_role(self.root, runtime, configuration)
        if runtime == 'antigravity':
            return self._prepare_antigravity(name, preset, caller, cwd, tools)
        try:
            role     = resolve_child_role(name, preset, self.root)
            adapter  = select_runtime_adapter(runtime)
            prepared = adapter.preflight_runtime_context(
                harness_root=self.root, git_common_directory=_git_common_directory(cwd),
                role=role, worktree=cwd, evidence=self.root, requested_skills=(),
            ).finalize()
        except RuntimeAdapterError as error:
            raise _native_error(error) from None
        request  = prepared.launch_document()["adapter_request"]
        evidence = prepared.evidence_document()
        if tools is not None:
            apply_child_tools(runtime, request, tools)
        # Record what launches: the frozen request (or its evidence) first,
        # then the preset; Codex keeps effort under its native key.
        model    = request.get("model") or evidence.get("model") or getattr(preset, "model", None)
        effort   = (request.get("reasoning_effort") or evidence.get("reasoning_effort")
                    or evidence.get("model_reasoning_effort") or getattr(preset, "reasoning_effort", None))
        return {
            "role":            name,
            "cwd":             str(cwd),
            "adapter_request": request,
            "connection":      prepared.launch_document().get("connection", {}),
            "evidence":        evidence,
            "applied":         {"configuration": name, "model": model, "reasoning_effort": effort},
            # Codex drops a disallowed owner tool (tasks) at start (551).
            **({"disallowed_tools": list(tools.get("disallowed_tools") or ())}
               if tools is not None and runtime == 'codex' else {}),
        }

    def _prepare_antigravity(
        self,
        name: str,
        preset: Any,
        caller: Caller,
        cwd: Path,
        tools: Mapping[str, Any] | None,
    ) -> dict:
        """Freeze an antigravity child's launch request through graftling's driver.

        The role's ``antigravity`` mapping becomes graftling's host settings and
        its model and effort the selection; graftling refuses what agy cannot
        run. The child reaches ``subagents`` over graftling's own channel.
        """
        from graphtraj.runtimes.antigravity.child import prepare_child

        if tools is not None:
            apply_child_tools('antigravity', {}, tools)
        prepared = prepare_child(preset, caller, cwd)
        return {
            "role":            name,
            "cwd":             prepared["cwd"],
            "adapter_request": prepared["adapter_request"],
            "evidence":        prepared["evidence"],
            "applied":         {"configuration": name, "model": preset.model,
                                "reasoning_effort": preset.reasoning_effort},
            **({"pass_env": list(preset.pass_env)} if preset.pass_env else {}),
        }

    def start(self, run: Run) -> None:
        """Start the native owner and return once the Runtime confirms its Session.

        A failure before that confirmation raises the Adapter's error; later
        failures are reported through ``run.events``.
        """
        if run.runtime == 'codex':
            self.codex.start(run)
            return
        if run.runtime == 'antigravity':
            from dataclasses import replace

            from graphtraj.interfaces.agents import graphtraj_fields

            # The child's Session header names this project and Agent, as other children's do.
            fields = graphtraj_fields(str(self.root), run.agent, extra_fields=run.extra_fields)
            self.antigravity.start(replace(run, extra_fields=fields))
            return
        adapter = select_runtime_adapter(run.runtime)
        ready   = threading.Event()
        failure: list[AgentsError] = []

        def created(session: str, pid: int) -> None:
            """Record the native Session and process before any model work."""
            run.events.session(session)
            run.events.process(runtime_pid=pid)

        try:
            request = dict(run.settings["adapter_request"])
            if run.runtime == 'claude' and run.session is not None:
                from graphtraj.runtimes.claude.adapter import current_cli

                # A resume runs the current CLI: an update removes the
                # versioned binary that the first execution resolved.
                request['executable'], request['version'] = current_cli()
            owner = adapter.managed_execution
            options = {}
            turn = owner(
                request, run.message, run.directory,
                lambda session, pid: ready.set(), dict(run.settings["evidence"]),
                trace_file=run.directory / "trace.jsonl", expected_session=run.session,
                session_created=created,
                **options,
            )
        except RuntimeAdapterError as error:
            raise _native_error(error) from None
        marker = getattr(turn, 'member_marker', None) if run.runtime in ('claude', 'codex', 'dsh', 'pi') else None
        if marker:
            # Reconciliation stops this child's escaped tools if its owner dies:
            # by marker (457) and by the descendants recorded in this file (459).
            facts = {'tool_marker': marker}
            if getattr(turn, 'tool_descendants', None) is not None:
                facts['tool_descendants'] = str(Path(turn.tool_descendants).resolve())
            run.events.process(**facts)
        from graphtraj.interfaces.agents import graphtraj_fields

        if run.runtime == 'claude':
            from graftling import AgentControl, bind

            child_driver = AdapterDriver(self.root, Path(run.settings['cwd']))
            control = AgentControl(self.root / '.graphtraj/swarm',
                                   {name: child_driver for name in SUPPORTED_RUNTIMES})
            bound = bind(control, Caller('claude-sdk', run.agent, turn.native_id, 'claude'),
                         archive=run.archive)

            def callback(request: Any) -> AgentsResult:
                """Ask the parent through the control that holds this Agent's parent's receiver."""
                asks = isinstance(request, dict) and request.get('action') == 'ask_parent'
                return run.call(request) if asks and run.call is not None else bound(request)

            turn.configure_independent(
                archive=run.archive, agents_callback=callback,
                extra_fields=graphtraj_fields(str(turn.request['harness_root']), turn.directory.name,
                                              extra_fields=run.extra_fields),
                extra_tools=self.child_tools(run))
            # Tool entries the child's Claude did not apply reach the parent's status (551).
            turn.tool_report = lambda check: run.events.process(tool_check=check)
        if run.runtime == 'dsh':
            from graphtraj.runtimes.dsh.driver import bind_agents

            bind_agents(turn, run, self)
        if run.runtime == 'pi':
            from graftling import read_config
            from graftling.sessions import SessionArchive

            report_unverified_tools(run)

            root = run.directory.parent.parent
            choices = read_config(root)
            turn.independent = True
            turn.archive = run.archive or (SessionArchive(root, **choices)
                                            if choices['save_normalized_sessions'] else None)
            if turn.archive is not None:
                turn.archive.save_normalized_sessions = choices['save_normalized_sessions']
                turn.archive.backfill_history = choices['backfill_history']
            turn.agent = run.agent
            turn.extra_fields = graphtraj_fields(str(turn.request['harness_root']), run.agent,
                                                 extra_fields=run.extra_fields)
            turn.agent_call = getattr(run, 'call', None)
            from graftling import extra_tool_table

            # The child's tasks entry beside subagents (551); PiExecution serves it.
            turn.extra_tools = extra_tool_table(self.child_tools(run))
        turn.parent_notice = lambda message, details: (run.events.request(details),
                                                       {"delivery": "retained"})[1]
        with _TURNS_LOCK:
            _TURNS[run.execution] = turn

        # Keep the owner until it reports the end, whichever thread called
        # start: a daemon caller (a Runner member's request) would make it daemon.
        thread = threading.Thread(target=self._own, args=(turn, run, failure),
                                  name=f"agents-{run.agent}", daemon=False)
        thread.start()
        while not ready.wait(0.05):
            if not thread.is_alive():
                thread.join()
                if failure:
                    raise failure[0]
                break

    @staticmethod
    def _own(turn: RuntimeTurn, run: Run, failure: list[AgentsError]) -> None:
        """Run the native owner to its end and report the native result."""
        def process(pid: int, outcome: dict | None = None) -> None:
            """Keep runtime process creation and exit facts."""
            if outcome is None:
                run.events.process(runtime_pid=pid)
            else:
                run.events.process(runtime_exit=outcome)

        try:
            with runtime_process_owner(process):
                result = turn.run()
            run.events.finished(
                result["outcome"], last_message=result.get("last_agent_message"),
                terminal_confirmed=result.get("terminal_confirmed", True),
            )
        except RuntimeAdapterError as error:
            failure.append(_native_error(error))
            run.events.finished("failed", error={"code": error.code, "message": error.message},
                                terminal_confirmed=error.terminal_confirmed)
        except Exception as error:
            failure.append(AgentsError("RUNTIME_WORKER_FAILED", str(error)))
            run.events.finished("failed", error={"code": "RUNTIME_WORKER_FAILED", "message": str(error)},
                                terminal_confirmed=False)
        finally:
            with _TURNS_LOCK:
                _TURNS.pop(run.execution, None)

    def deliver(self, run: Run, message: str) -> None:
        """Send input into the running native execution."""
        if run.runtime in ('codex', 'antigravity'):
            self._graftling_driver(run).deliver(run, message)
            return
        self._operate(run, operation="send", instruction=message)

    def interrupt(self, run: Run) -> bool:
        """Request the native stop; ``run()`` keeps ownership until it ends."""
        if run.runtime in ('codex', 'antigravity'):
            return self._graftling_driver(run).interrupt(run)
        return self._turn(run).terminate()

    def requests(self, run: Run) -> list[dict]:
        """Return the native approval or input requests still pending."""
        if run.runtime in ('codex', 'antigravity'):
            return self._graftling_driver(run).requests(run)
        return self._operate(run, operation="requests")["requests"]

    def reply(self, run: Run, request: Mapping[str, Any], response: Mapping[str, Any]) -> dict:
        """Submit one explicit native allow/deny reply."""
        if run.runtime in ('codex', 'antigravity'):
            return self._graftling_driver(run).reply(run, request, response)
        return self._operate(run, operation="reply", request_token=request.get("request_token"),
                             response=dict(response))

    def _graftling_driver(self, run: Run) -> Any:
        """Return graftling's own driver that owns ``run``: Codex's or Antigravity's."""
        return self.codex if run.runtime == 'codex' else self.antigravity

    @staticmethod
    def _turn(run: Run) -> RuntimeTurn:
        """Return this process's native owner of ``run``."""
        with _TURNS_LOCK:
            turn = _TURNS.get(run.execution)
        if turn is None:
            raise AgentsError("not-owned", "This process does not own the native execution.")
        return turn

    def _operate(self, run: Run, **request: Any) -> dict:
        """Apply one Adapter operation to the exact Session and invocation."""
        turn = self._turn(run)
        try:
            return turn.operate({**request, "session": turn.session, "execution_id": turn.execution_id})
        except RuntimeAdapterError as error:
            raise _native_error(error) from None
