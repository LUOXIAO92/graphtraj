"""Session-scoped CLI transport over the existing Worker's file connection."""

from __future__ import annotations

from graphtraj.configuration.project_configuration import cli_directory
from graphtraj.configuration import project_configuration

import os
import sys
import hashlib
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Collection, Iterator, Mapping

from graphtraj.execution.runner_connection import connection_operation, worker_connection
from graphtraj.execution.runner_models import RunnerError
from graphtraj.execution.runner_status import process_caller_alias, read_alias_mapping, runtime_caller
from graphtraj.interfaces.gateway import ValidationErrors, handle_request, invalid_input, read_arguments_file
from graphtraj.interfaces.tools import ToolResult
from graphtraj.runtimes.runtime_adapter import recovery_review
from graphtraj.workspace.runner_project import discover_project_root, discover_runner_directory


CONNECTION_ENV = 'GRAPHTRAJ_CLI_CONNECTION'
_SERVICE = {'executable': sys.executable, 'module': __file__,
            'sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'configuration_sha256': hashlib.sha256(Path(project_configuration.__file__).read_bytes()).hexdigest()}


def _caller_in_scope(document_cwd: Any, root: Path, runner: Path, alias: str) -> bool:
    """Whether one caller directory is the bound project or this Session's Worktree.

    A restricted Runtime cannot read the Harness Project Root, so its public CLI
    runs from the Worktree the Runner recorded for that Session. That recorded
    directory and paths inside it are the Session's own project scope; every
    other directory, including another project's, stays refused.
    """
    if not isinstance(document_cwd, str):
        return False
    if document_cwd == str(root):
        return True
    try:
        mapping, _ = read_alias_mapping(runner, alias)
    except RunnerError:
        return False
    worktree = mapping.get('worktree_path')
    if not isinstance(worktree, str) or not worktree:
        return False
    try:
        return Path(document_cwd).resolve().is_relative_to(Path(worktree).resolve())
    except (OSError, ValueError):
        return False


def _session_workspace(root: Path, runner: Path, alias: str) -> Path:
    """Return the directory the Runner recorded for one verified Session.

    A Session without a Runner record, such as a Main host's, works in the
    project itself. A record whose Worktree is missing or is not a directory
    is refused rather than replaced by another directory.
    """
    try:
        mapping, _ = read_alias_mapping(runner, alias)
    except RunnerError as error:
        if error.code == 'alias-not-found':
            return root.resolve()
        raise

    worktree = mapping.get('worktree_path')
    if not isinstance(worktree, str) or not worktree or not Path(worktree).is_dir():
        raise RunnerError('invalid-config', "This Session's recorded Worktree is unavailable.")
    return Path(worktree).resolve()


def _read_session_arguments(request: Any, workspace: Path) -> tuple[Any, dict | None]:
    """Read a bound MCP request's ``arguments_file`` within the Session's workspace.

    The file follows the same rules as for a local caller: it stays inside
    ``workspace`` after links are followed and outside GraphTraj's private
    ``.graphtraj`` records.

    Returns
    -------
    tuple
        The ``tasks`` request with its file read, and ``None``; or, when the
        ``subagents`` feature's ``arguments`` are an MCP ``subagents`` request
        naming a file, the unchanged request and that ``subagents`` request
        with its file read, still to be validated by graftling.

    Raises
    ------
    ValidationErrors
        One ``request.arguments_file`` problem.
    """
    request = read_arguments_file(request, workspace)
    agents  = request.get('arguments') if isinstance(request, dict) and request.get('feature') == 'subagents' else None
    if isinstance(agents, dict) and 'arguments_file' in agents:
        return request, read_arguments_file(agents, workspace)
    return request, None


@contextmanager
def cli_connection(
    root: Path,
    alias: str,
    allowed_features: Collection[str],
    recovery_reviewer: Callable[[dict], dict] | None = None,
    directory: Path | None = None,
    native_context: Callable[[], dict | None] | None = None,
    native_authorizer: Callable[[dict, dict], tuple[str | None, Collection[str]]] | None = None,
) -> Iterator[str]:
    """Serve one Session using its actual ownership and selected approval route.

    Only this ephemeral directory is granted to the Session. The surrounding
    private tree and other Sessions' channels remain denied. No control records
    or caller-selectable identities are published in the directory. A Runtime
    whose sandbox only permits writing inside its own Worktree passes that
    sandbox-visible directory; every other caller keeps the shared location
    beside the Runner records.
    """
    runner = discover_runner_directory(root)
    if directory is None:
        directory = cli_directory(root)
    directory.mkdir(parents=True, exist_ok=True)

    def authenticate(pid: int) -> None:
        """Require this channel's live Session to own the kernel-observed writer."""
        if process_caller_alias(runner, pid) != alias:
            raise RunnerError('authority-denied', 'The CLI request is not owned by this live Session.')

    def operate(document: dict) -> dict:
        """Bind verified identity before entering the same gateway as native tools.

        A CLI request names its caller directory in ``cwd``, which must be the
        project or this Session's Worktree. A bound MCP request names none:
        its server may run in a directory the host never chose, so its
        ``arguments_file`` is read here within this Session's own workspace.
        """
        native = {'native'} if native_context is not None else set()
        bound  = isinstance(document, dict) and set(document) == {'request'} | native
        if not bound and (not isinstance(document, dict) or set(document) != {'cwd', 'request'} | native
                          or not _caller_in_scope(document['cwd'], root, runner, alias)):
            raise RunnerError(
                'invalid-config',
                "Agent Runner must be invoked from the Harness Project Root or this Session's Worktree.",
            )
        identity, features = alias, allowed_features
        if native_authorizer is not None:
            identity, features = native_authorizer(document.get('native'), document['request'])
        elif native_context is not None:
            from graftling import AgentsError, verify_native_context

            try:
                verify_native_context(document['native'], native_context())
            except AgentsError as error:
                raise RunnerError(error.code, error.message) from error

        request, agents = document['request'], None
        if bound:
            try:
                request, agents = _read_session_arguments(request, _session_workspace(root, runner, alias))
            except ValidationErrors as error:
                return {'document': invalid_input(error.errors).document, 'failed': True}

        with runtime_caller(runner, identity), recovery_review(recovery_reviewer):
            if agents is None:
                result = handle_request(request, cwd=root, allowed_features=features)
            else:
                from graftling import handle_request as discover_agents

                # graftling validates the subagents request read from its file and
                # passes its action to the same feature, as for a local caller.
                result = discover_agents(agents, lambda action: handle_request(
                    {**request, 'arguments': action}, cwd=root, allowed_features=features))
        if document['request'].get('action') == 'discover' and not result.failed:
            result.document['service'] = {'host': _SERVICE}
        return {'document': result.document, 'failed': result.failed}

    with worker_connection(directory, operate, authenticate=authenticate) as address:
        yield address


def agents_dispatch(
    request: Mapping[str, Any], cwd: Path | None, *, native_context: dict | None = None,
) -> ToolResult:
    """Run one ``subagents`` action over this process's bound channel, else in this project.

    Both MCP entries and the ``subagents`` CLI use this one route, so a Task
    member's control stays in the host that verifies its caller. ``cwd`` is
    ``None`` only for a bound MCP request, as for :func:`forward_request`.
    """
    envelope = {'action': 'execute', 'feature': 'subagents', 'arguments': dict(request)}
    answer = forward_request(envelope, cwd, native_context=native_context)
    return answer if answer is not None else handle_request(envelope, cwd=cwd)


def agents_host(cwd: Path) -> Callable[[dict], Any] | None:
    """Claim the independent ``subagents`` CLI only inside GraphTraj (``graftling.hosts`` entry).

    A process bound to a Task channel, or a caller inside a Harness project,
    uses ``agents_dispatch``; anywhere else the CLI keeps its own owner. The
    environment only locates the channel; the host still verifies the caller.
    """
    if CONNECTION_ENV not in os.environ:
        try:
            discover_project_root(cwd)
        except RunnerError:
            return None

    def dispatch(request: dict) -> Any:
        """Report a host rejection in the CLI's own error shape."""
        from graftling import AgentsError, AgentsResult
        from graphtraj.configuration.project_configuration import ProjectConfigurationError
        from graphtraj.runtimes.runtime_adapter import RuntimeAdapterError

        try:
            result = agents_dispatch(request, cwd)
        except (RunnerError, RuntimeAdapterError, ProjectConfigurationError) as error:
            raise AgentsError(getattr(error, 'code', 'operation-failed'), str(error)) from error
        document = result.document
        if result.failed and isinstance(document.get('diagnostic'), dict):
            # Name the entry so a checker can attribute a CLI status failure.
            document = {**document, 'diagnostic': {**document['diagnostic'], 'entry': 'cli'}}
        return AgentsResult(document, failed=result.failed)

    return dispatch


def forward_cli(feature: str, arguments: dict, cwd: Path) -> ToolResult | None:
    """Forward only when a host channel is present; a failed channel never falls back.

    The environment locates a channel but grants no identity. Removing it leaves
    ordinary CLI identity checks in place, including inaccessible-record denial.
    """
    return forward_request({'action': 'execute', 'feature': feature, 'arguments': arguments}, cwd)


def forward_request(
    request: Mapping[str, Any], cwd: Path | None, *, native_context: dict | None = None,
) -> ToolResult | None:
    """Forward the public discovery/operation envelope over the same bound channel.

    A process that also carries an independent agents connection is refused:
    which owner it belongs to is ambiguous. A CLI caller sends its directory,
    which the host checks. A bound MCP server passes ``cwd=None`` and sends
    none: the host then uses the verified Session's own workspace, also for
    the request's ``arguments_file``.
    """
    address = os.environ.get(CONNECTION_ENV)
    if address is None:
        return None
    if 'GRAFTLING_CONNECTION' in os.environ:
        raise RunnerError('authority-denied', 'Both independent and GraphTraj connections are present.')
    if not address:
        raise RunnerError('operation-unavailable', 'The Session CLI host connection is unavailable.')
    # The host removes a request when it accepts it. Reads, status, interrupt,
    # recovery and writes have no fixed duration once accepted, so the owner's
    # own reply is awaited until it arrives or the host closes the channel.
    # Only a request the host never accepts ends at the ordinary deadline.
    from graftling import client_native_context

    native = native_context if native_context is not None else client_native_context()
    response = connection_operation(address, {
        **({'cwd': str(cwd.resolve())} if cwd is not None else {}),
        'request': request,
        **({'native': native} if native is not None else {}),
    }, authenticate=True, await_accepted=True, stoppable=True)
    return ToolResult(response['document'], failed=response['failed'])
