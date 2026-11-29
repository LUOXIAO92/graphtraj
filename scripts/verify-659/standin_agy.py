"""A STAND-IN for the user's interactive Antigravity session (Task 659 rehearsal only). Never Antigravity.

    python -I standin_agy.py <project> <plugin> <variant> <session file>

Like Antigravity's documented workspace-plugin contract (as graftling's tests/antigravity_standin.py
and GraphTraj's 658 tests drive it), it starts the plugin's stdio MCP server from
<project>/.agents/plugins/<plugin>/mcp_config.json as its own child, and runs every hook group's
handlers of hooks.json (the product's and capture-659) through /bin/sh in the plugin directory with
the event JSON on stdin; a PreToolUse whose handlers answer deny is not called. It then plays the
README's prompts of the user's session for that project and writes what the user would see to
<session file> (the stand-in for 659-session.txt).

Hook inputs have the shape the real agy CLI session sent (Task 659 capture): the same keys,
toolCall {args, id, name} with agy's toolSummary added to args (not to the MCP arguments),
PostToolUse with error, and Stop after every turn. The native subagent is the real one: its own
conversation in the same process, the same keys, no parent marker, an empty lastUserInput. As in
659's second real run, the top-level SessionStart runs before the host listens (here: before the
server starts), so it reaches no host.

variant is a label only (the sequence is the same); the rehearsal runs it against four graftlings:
         good            the bundle's head ebf20b4e: judge must PASS
         r2-graftling    75f2b6da (V659_GRAFTLING=r2): nothing is bound, every call is denied, as
                         in project 2 of the second real run; judge FAILs
         prev-graftling  eead6ddc (V659_GRAFTLING=prev): the subagent is served, judge FAILs criterion 4
         old-graftling   5bdcd37 (V659_GRAFTLING=base): every call refused, as in the first real session
"""
import json
import re
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

project, plugin, variant, session_file = Path(sys.argv[1]), sys.argv[2], sys.argv[3], Path(sys.argv[4])
directory = project / '.agents' / 'plugins' / plugin
servers = json.loads((directory / 'mcp_config.json').read_text())['mcpServers']
[(server_key, entry)] = servers.items()
groups = json.loads((directory / 'hooks.json').read_text())
lines = []


def say(text: str) -> None:
    lines.append(text)
    session_file.write_text('\n'.join(lines) + '\n', encoding='utf-8')


server = None
replies, lock, changed = {}, threading.Lock(), threading.Condition()


def read() -> None:
    for line in server.stdout:
        message = json.loads(line)
        with changed:
            if 'id' in message and 'method' not in message:
                replies[message['id']] = message
            changed.notify_all()


def start_server() -> None:
    """Start the plugin's MCP server as agy does, and read its replies."""
    global server
    server = subprocess.Popen([entry['command'], *entry['args']], cwd=entry['cwd'], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True)
    threading.Thread(target=read, daemon=True).start()


counter = [0]


def rpc(method: str, params: dict) -> dict:
    with lock:
        counter[0] += 1
        identity = counter[0]
        server.stdin.write(json.dumps({'jsonrpc': '2.0', 'id': identity, 'method': method, 'params': params}) + '\n')
        server.stdin.flush()
    with changed:
        assert changed.wait_for(lambda: identity in replies, 180), f'no reply to {method}'
        return replies.pop(identity)


def run_hooks(event: str, document: dict) -> list:
    answers = []
    for group in groups.values():
        for item in group.get(event, []):
            if 'matcher' in item:
                if not re.fullmatch(item['matcher'], document['toolCall']['name']):
                    continue
                handlers = item['hooks']
            else:
                handlers = [item]
            for handler in handlers:
                done = subprocess.run(['/bin/sh', '-c', handler['command']], cwd=directory, input=json.dumps(document),
                                      capture_output=True, text=True, timeout=handler.get('timeout', 30))
                answers.append(json.loads(done.stdout) if done.returncode == 0 and done.stdout.strip() else {})
    return answers


def base(event: str, conversation: str, **extra) -> dict:
    """The keys every hook input of the real agy CLI session had (Task 659 capture; values are stand-ins)."""
    return {'artifactDirectoryPath': str(project / '.stand-in-artifacts'), 'conversationId': conversation,
            'cwd': str(project), 'hookEventName': event, 'lastUserInput': 'stand-in prompt',
            'modelName': 'stand-in model', 'transcriptPath': str(project / '.stand-in-transcript'),
            'workspacePaths': [str(project)], **extra}


def turn_end(conversation: str, **extra) -> None:
    """agy runs Stop after every turn (terminationReason NO_TOOL_CALL), not only at the session's end."""
    run_hooks('Stop', base('Stop', conversation, continuationActive=False, error='', executionNum=0, fullyIdle=True,
                           terminationReason='NO_TOOL_CALL', **extra))


def call(conversation: str, tool: str, arguments: dict, **extra) -> dict | None:
    """The model calls one host tool as agy does; the user sees its result (or the hook's denial).

    The hook's toolCall is {args, id, name} and agy adds a toolSummary to args; the MCP tools/call
    arguments do not carry it (the real session's refusal shows the two differ).
    """
    tool_call = {'args': {**arguments, 'toolSummary': f'Stand-in summary of {tool}'},
                 'id': f'call_{uuid.uuid4().int % 10**19}', 'name': f'mcp_{plugin}_{server_key}_{tool}'}
    event = base('PreToolUse', conversation, stepIdx=len(lines), toolCall=tool_call, **extra)
    denied = [answer for answer in run_hooks('PreToolUse', event) if answer.get('decision') == 'deny']
    say(f'> {tool} {json.dumps(arguments)}')
    if denied:
        say(f'  PreToolUse denied: {denied[0].get("reason")}')
        return None
    result = rpc('tools/call', {'name': tool, 'arguments': arguments})['result']
    text = json.dumps(result.get('structuredContent'), ensure_ascii=False)
    run_hooks('PostToolUse', {**event, 'hookEventName': 'PostToolUse', 'error': text if result.get('isError') else ''})
    say('  ' + text)
    return result.get('structuredContent')


def execute(feature: str, **arguments) -> dict:
    return {'action': 'execute', 'feature': feature, 'arguments': arguments}


top, sub = str(uuid.uuid4()), str(uuid.uuid4())
# 659 r2: agy ran the top-level SessionStart before the host listened, so it reached no host. Here it runs
# before the server even starts, which makes that deterministic; only the first prompted PreToolUse can bind.
run_hooks('SessionStart', base('SessionStart', top))
start_server()
rpc('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}})
listed = [tool['name'] for tool in rpc('tools/list', {})['result']['tools']]
say(f'(stand-in) tools listed by the server: {listed}')
turn_end(top)                                    # step 0: no tool call
call(top, 'subagents', {'action': 'discover'})
if plugin == 'graphtraj':
    call(top, 'tasks', {'action': 'discover'})
turn_end(top)
first = call(top, 'subagents', execute('create', runtime='claude', instruction='Reply with exactly: 659-one'))
if first and first.get('agent'):
    call(top, 'subagents', execute('wait', agent=first['agent'], timeout_seconds=120))
turn_end(top)
call(top, 'subagents', execute('create', runtime='claude', instruction='Reply with exactly: 659-two'))
turn_end(top)
time.sleep(8)                                    # the user waits until the second child has ended
call(top, 'subagents', {'action': 'discover'})
turn_end(top)
call(top, 'subagents', execute('create', runtime='antigravity', instruction='Reply with exactly: 659-three'))
turn_end(top)
# The native subagent as the real agy session ran it (659): its own conversation in the same agy process, the
# same keys, no parent marker, an empty lastUserInput; the parent's Stop meanwhile has fullyIdle false.
run_hooks('SessionStart', base('SessionStart', sub, lastUserInput=''))
say('(stand-in) native subagent (invoke_subagent) calls the host tool:')
call(sub, 'subagents', execute('create', runtime='claude', instruction='Reply with exactly: 659-sub'), lastUserInput='')
run_hooks('Stop', base('Stop', top, continuationActive=False, error='', executionNum=0, fullyIdle=False,
                       terminationReason='NO_TOOL_CALL'))
turn_end(sub, lastUserInput='')
turn_end(top)
server.stdin.close()
server.wait(60)
session_file.write_text('\n'.join(lines) + '\n', encoding='utf-8')
print(f'stand-in session ({variant}) done: {len(lines)} lines, server exit {server.returncode}')
