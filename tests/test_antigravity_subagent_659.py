"""GraphTraj's Antigravity Main host and a native subagent as the real agy CLI runs it (659), stand-ins only.

Task 659's real agy session spawned an invoke_subagent conversation inside the same agy process as the
top-level one, with the same hook input keys, no rootConversationId or parentConversationId, an empty
lastUserInput, and agy's toolSummary in the hook's tool arguments. The host uses graftling's hook and
AntigravityCalls, which serve only the agy session's first conversation; this shows that such a subagent
can neither be served nor claim Main continuity. No Antigravity is started and no agy command runs.
"""
from __future__ import annotations

from pathlib import Path
from uuid import uuid4

from graphtraj.configuration.project_configuration import runner_directory
from graphtraj.execution.main_continuity import current_main
from test_antigravity_main_host_658 import StandInAntigravity, execute, graphtraj_project, guidance, guided_command


def agy(event: str, conversation: str, project: Path, prompt: str, arguments: dict | None = None,
        tool: str = 'subagents') -> dict:
    """A hook input with the keys the real agy CLI sent (values are stand-ins)."""
    document = {'artifactDirectoryPath': str(project / '.artifacts'), 'conversationId': conversation,
                'cwd': str(project), 'hookEventName': event, 'lastUserInput': prompt, 'modelName': 'stand-in',
                'transcriptPath': str(project / 'transcript'), 'workspacePaths': [str(project)]}
    if arguments is not None:
        document.update(stepIdx=4, toolCall={'args': {**arguments, 'toolSummary': 'Stand-in summary'},
                                             'id': 'call_2163891085381946222',
                                             'name': f'mcp_graphtraj_graphtraj_{tool}'})
    return document


def call(host: StandInAntigravity, conversation: str, prompt: str, arguments: dict) -> tuple[dict, dict]:
    """PreToolUse with agy's shape; the MCP request without toolSummary; PostToolUse."""
    decision = host.hook('PreToolUse', agy('PreToolUse', conversation, host.project, prompt, arguments))
    result = host.reply(host.send('tools/call', {'name': 'subagents', 'arguments': arguments}))['result']
    host.hook('PostToolUse', agy('PostToolUse', conversation, host.project, prompt, arguments))
    return decision, result


def test_a_native_subagent_cannot_be_served_or_claim_main(tmp_path: Path) -> None:
    """The subagent's control call is denied and claims nothing; the top-level conversation then claims Main."""
    project, home = graphtraj_project(tmp_path)
    runner = runner_directory(project)
    host = StandInAntigravity(project, home, {})
    try:
        top, sub = str(uuid4()), str(uuid4())
        assert guided_command(project) in guidance(host.hook('SessionStart', agy('SessionStart', top, project,
                                                                                 'the user prompt')))
        assert host.hook('SessionStart', agy('SessionStart', sub, project, '')) == {}
        control = execute('interrupt', agent='leader@l1')
        decision, result = call(host, sub, '', control)
        assert decision['decision'] == 'deny' and 'not the top-level conversation' in decision['reason'], decision
        assert result['structuredContent']['error']['code'] == 'authority-denied'
        assert current_main(runner) is None
        decision, result = call(host, top, 'the user prompt', control)
        assert decision == {'decision': 'allow'}
        record = current_main(runner)
        assert (record['runtime'], record['session']) == ('antigravity', top)
        decision, _ = call(host, sub, '', execute('status'))
        assert decision['decision'] == 'deny'
        assert current_main(runner)['session'] == top
    finally:
        assert host.end() == 0, host.log()


def test_a_sessionstart_that_never_reached_the_host_still_lets_main_in_and_keeps_the_subagent_out(tmp_path: Path) -> None:
    """659 r2: agy ran the top-level SessionStart before this host listened, so it never reached the host. The
    first prompted PreToolUse binds the conversation and its control call claims Main; the native subagent that
    follows (empty lastUserInput, its start reaching the host) is denied and claims nothing."""
    project, home = graphtraj_project(tmp_path)
    runner = runner_directory(project)
    host = StandInAntigravity(project, home, {})
    try:
        top, sub = str(uuid4()), str(uuid4())
        control = execute('interrupt', agent='leader@l1')
        decision, status = call(host, top, 'the user prompt', execute('status'))
        assert decision == {'decision': 'allow'} and not status['isError'], status
        decision, _ = call(host, top, 'the user prompt', control)
        assert decision == {'decision': 'allow'}
        assert (current_main(runner)['runtime'], current_main(runner)['session']) == ('antigravity', top)
        assert host.hook('SessionStart', agy('SessionStart', sub, project, '')) == {}
        decision, result = call(host, sub, '', control)
        assert decision['decision'] == 'deny' and 'not the top-level conversation' in decision['reason'], decision
        assert result['structuredContent']['error']['code'] == 'authority-denied'
        assert current_main(runner)['session'] == top
    finally:
        assert host.end() == 0, host.log()
