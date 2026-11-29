"""A STAND-IN for the user's interactive agy session of step A (Task 660 rehearsal only). Never Antigravity.

    python -I standin660.py <project> <variant> <session file>

It is 659's standin_agy.py with step A's prompts: it starts GraphTraj's plugin MCP server from
<project>/.agents/plugins/graphtraj/mcp_config.json as its own child and runs every handler of the
plugin's hooks.json through /bin/sh in the plugin directory, with the hook inputs the real agy CLI
session sent in Task 659 (the same keys, toolSummary in the hook args but not in the MCP arguments,
PostToolUse with error, Stop after every turn, the top-level SessionStart before the host listens).

variant  read   step A as written: one conversation, tasks task_graph and subagents status (Ar must PASS)
         woken  the same, then one control call (subagents create) that a careless prompt could make
                (Ar must FAIL: a control call served, Main claimed)
"""
import json
import re
import subprocess
import sys
import threading
import uuid
from pathlib import Path

project, variant, session_file = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
plugin = 'graphtraj'
directory = project / '.agents' / 'plugins' / plugin
[(server_key, entry)] = json.loads((directory / 'mcp_config.json').read_text())['mcpServers'].items()
groups = json.loads((directory / 'hooks.json').read_text())
lines, replies, counter = [], {}, [0]
lock, changed = threading.Lock(), threading.Condition()


def say(text: str) -> None:
    lines.append(text)
    session_file.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def read() -> None:
    for line in server.stdout:
        message = json.loads(line)
        with changed:
            if 'id' in message and 'method' not in message:
                replies[message['id']] = message
            changed.notify_all()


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
    return {'artifactDirectoryPath': str(project / '.stand-in-artifacts'), 'conversationId': conversation,
            'cwd': str(project), 'hookEventName': event, 'lastUserInput': 'stand-in prompt',
            'modelName': 'stand-in model', 'transcriptPath': str(project / '.stand-in-transcript'),
            'workspacePaths': [str(project)], **extra}


def turn_end(conversation: str) -> None:
    run_hooks('Stop', base('Stop', conversation, continuationActive=False, error='', executionNum=0, fullyIdle=True,
                           terminationReason='NO_TOOL_CALL'))


def call(conversation: str, tool: str, arguments: dict) -> None:
    tool_call = {'args': {**arguments, 'toolSummary': f'Stand-in summary of {tool}'},
                 'id': f'call_{uuid.uuid4().int % 10**19}', 'name': f'mcp_{plugin}_{server_key}_{tool}'}
    event = base('PreToolUse', conversation, stepIdx=len(lines), toolCall=tool_call)
    denied = [answer for answer in run_hooks('PreToolUse', event) if answer.get('decision') == 'deny']
    say(f'> {tool} {json.dumps(arguments)}')
    if denied:
        say(f'  PreToolUse denied: {denied[0].get("reason")}')
        return
    result = rpc('tools/call', {'name': tool, 'arguments': arguments})['result']
    text = json.dumps(result.get('structuredContent'), ensure_ascii=False)
    run_hooks('PostToolUse', {**event, 'hookEventName': 'PostToolUse', 'error': text if result.get('isError') else ''})
    say('  ' + text[:2000])


top = str(uuid.uuid4())
run_hooks('SessionStart', base('SessionStart', top))   # before the host listens, as in 659's second real run
server = subprocess.Popen([entry['command'], *entry['args']], cwd=entry['cwd'], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True)
threading.Thread(target=read, daemon=True).start()
rpc('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}})
say(f'(stand-in) tools listed by the server: {[tool["name"] for tool in rpc("tools/list", {})["result"]["tools"]]}')
turn_end(top)                                                         # step 0: no tool
call(top, 'tasks', {'action': 'execute', 'feature': 'task_graph', 'arguments': {'view': 'current'}})
turn_end(top)                                                         # step 1
call(top, 'subagents', {'action': 'execute', 'feature': 'status', 'arguments': {}})
turn_end(top)                                                         # step 2
if variant == 'woken':
    call(top, 'subagents', {'action': 'execute', 'feature': 'create',
                            'arguments': {'runtime': 'claude', 'instruction': 'Reply with exactly: 660-woken'}})
    turn_end(top)
server.stdin.close()
server.wait(60)
session_file.write_text('\n'.join(lines) + '\n', encoding='utf-8')
print(f'stand-in session ({variant}) done: {len(lines)} lines, server exit {server.returncode}')
