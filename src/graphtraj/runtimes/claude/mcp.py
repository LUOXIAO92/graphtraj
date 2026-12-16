"""Claude's single progressive MCP entry using shared stdio framing.

An external native host supplies its per-call binding through ``host.main``.
Managed callers continue using their existing authenticated gateway channel.
"""
from __future__ import annotations

import functools
import json
import os
from pathlib import Path
import sys
import traceback
from typing import Callable, TextIO

import yaml

from graftling import (AgentsError, AgentsResult, ConcurrentServer, handle_request as discover_agents,
                         mcp_error_response, mcp_respond, mcp_result_response, mcp_tool_documents)
from graphtraj.execution.runner_models import RunnerError
from graphtraj.interfaces.gateway import (INPUT_SCHEMA, ValidationErrors, handle_request, invalid_input,
                                         read_arguments_file)
from graphtraj.interfaces.hosted_cli import CONNECTION_ENV, agents_dispatch, forward_request
from graphtraj.runtimes.runtime_adapter import RuntimeAdapterError, recovery_review


# The MCP server key GraphTraj registers: Claude Code shows mcp__graphtraj__subagents/tasks
# (before 514 the key was ``agents``, which retained records still show; before
# 592 the tool was ``agents``).
SERVER = {'name': 'graphtraj', 'version': '1'}


def descriptors() -> list[dict]:
    """Expose subagents and the GraphTraj tasks entry."""
    return mcp_tool_documents() + [{
        'name': 'tasks', 'description': 'Discover, describe, or execute Task features.',
        'inputSchema': INPUT_SCHEMA,
    }]


def serve(
    input_stream: TextIO,
    output_stream: TextIO,
    cwd: Path,
    native_call: Callable[..., AgentsResult] | None = None,
    reviewer: Callable[[dict, object], dict] | None = None,
) -> None:
    """Expose the lightweight entries; the actual host retains caller authority.

    ``native_call(request, tool)`` serves both ``subagents`` and ``tasks`` for a
    verified native Main host. By default every review that host's call needs
    (recovery, role organization, retirement or replacement, Runtime connection
    save) asks Claude Code itself through MCP elicitation: its own dialog shows
    the exact change, and only its accept applies it in this same call. A host
    may supply ``reviewer(proposal, feature)`` to handle reviews through its own
    approval channel instead. Calls run concurrently; while a review waits,
    other calls are still served.

    A Runner member's process carries its Session channel in
    ``GRAPHTRAJ_CLI_CONNECTION``. Claude Code may start that process in a
    directory of its own, so ``cwd`` is then not used: requests, including an
    ``arguments_file``, go to the host unchanged, and the host reads the file
    within the Worktree it recorded for the verified Session. Without a
    channel, ``cwd`` is the trusted directory, as for a local caller.
    """
    capabilities: dict = {}
    server = ConcurrentServer(input_stream, output_stream)

    # The variable only locates the channel; the host decides identity and scope.
    bound     = native_call is None and CONNECTION_ENV in os.environ
    workspace = None if bound else cwd

    def review(proposal: dict, feature: object) -> dict:
        """Wait for Claude Code's own accept, decline or cancel of this change."""
        from graphtraj.interfaces.mcp import elicit_routed

        if not isinstance(capabilities.get('elicitation'), dict):
            # Shared with the Antigravity Main host, which serves through this function.
            raise RunnerError('native-approval-unavailable',
                              'This MCP client (Claude Code or Antigravity) offers no MCP elicitation '
                              'for approval; nothing was applied.')
        return elicit_routed(server, proposal, feature, lambda result: result.get('content') in (None, {}))

    def tasks(request: dict) -> AgentsResult:
        """Reuse Task authority through the native host or its existing hosted channel."""
        if request.get('feature') == 'subagents':
            raise AgentsError('invalid-input', 'Use the subagents entry for Agent controls.')
        if native_call is not None:
            answer = native_call(request, 'tasks')
        else:
            answer = forward_request(request, workspace)
            answer = answer if answer is not None else handle_request(request, cwd=cwd)
        if request.get('action') == 'discover' and 'features' in answer.document:
            return AgentsResult({**answer.document, 'features': [item for item in answer.document['features']
                                if item['feature'] != 'subagents']}, failed=answer.failed)
        return answer

    def dispatch(request: dict) -> AgentsResult:
        """Use the already-bound gateway; never manufacture an anonymous Main."""
        return agents_dispatch(request, workspace)

    def call(identity: object, params: dict) -> dict:
        """Return shared discovery or execution without expanding the tool list."""
        if params.get('name') not in [item['name'] for item in descriptors()] or not isinstance(params.get('arguments', {}), dict):
            return mcp_error_response(identity, -32602, 'Expected subagents or tasks and object arguments.')
        try:
            # A native association matches Claude Code's exact tool input, so
            # the native backend reads the arguments file for the call it runs
            # (575). A bound member's host reads it within the Session's
            # Worktree. Otherwise the trusted local directory bounds the file here.
            arguments = params.get('arguments', {})
            if native_call is None and not bound:
                arguments = read_arguments_file(arguments, cwd)
            # Only a verified native Main host's own call reaches this reviewer;
            # an operation without review never invokes it.
            selected = reviewer if reviewer is not None else (review if native_call is not None else None)
            active   = (functools.partial(selected, feature=arguments.get('feature'))
                        if selected is review
                        else (lambda proposal, fn=selected, feat=arguments.get('feature'): fn(proposal, feat))
                        if selected is not None else None)
            with recovery_review(active):
                if params['name'] == 'tasks':
                    result = tasks(arguments)
                elif native_call is not None:
                    result = native_call(arguments)
                elif bound and 'arguments_file' in arguments:
                    # Local validation cannot read the file; the host validates after reading it.
                    result = dispatch(arguments)
                else:
                    result = discover_agents(arguments, dispatch)
        except ValidationErrors as error:
            result = invalid_input(error.errors)
        except (AgentsError, RunnerError, RuntimeAdapterError) as error:
            result = AgentsResult({'error': {'code': error.code, 'message': error.message}}, failed=True)
        except (OSError, UnicodeError, ValueError, yaml.YAMLError) as error:
            # A rejected Task operation is a tool failure, as in graphtraj-mcp;
            # it must never end the host that serves this Main's later calls.
            result = AgentsResult({'error': {'code': 'operation-failed', 'message': str(error)}}, failed=True)
        except Exception as error:
            # Keep serving; the traceback goes to the host's own diagnostics.
            traceback.print_exc(file=sys.stderr)
            result = AgentsResult({'error': {'code': 'internal-error',
                                             'message': f'{type(error).__name__}: {error}'}}, failed=True)
        return mcp_result_response(identity, {
            'content': [{'type': 'text', 'text': json.dumps(result.document, ensure_ascii=False)}],
            'structuredContent': result.document, 'isError': result.failed,
        })

    def answer(message: dict) -> dict | None:
        """Keep the client's declared capabilities for its later review."""
        params = message.get('params')
        if message.get('method') == 'initialize' and isinstance(params, dict):
            capabilities.update(params.get('capabilities') or {})
        return mcp_respond(message, descriptors, call, SERVER)

    server.serve(answer)


def main() -> None:
    """Serve only an existing host association, with no caller flags."""
    serve(sys.stdin, sys.stdout, Path.cwd())


if __name__ == '__main__':
    main()
