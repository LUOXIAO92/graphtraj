"""A STAND-IN for the user's interactive Antigravity session (Task 659 rehearsal only). Never Antigravity.

    python -I standin_agy.py <project> <plugin> <variant> <session file>

Like Antigravity's documented workspace-plugin contract (as graftling's tests/antigravity_standin.py
and GraphTraj's 658 tests drive it), it starts the plugin's stdio MCP server from
<project>/.agents/plugins/<plugin>/mcp_config.json as its own child, and runs every hook group's
handlers of hooks.json (the product's and capture-659) through /bin/sh in the plugin directory with
the event JSON on stdin; a PreToolUse whose handlers answer deny is not called. It then plays the
README's prompts of the user's session for that project and writes what the user would see to
<session file> (the stand-in for 659-session.txt).

variant: good            the README's sequence; the native subagent's hook input carries
                         rootConversationId and parentConversationId
         subagent-unmarked the native subagent's hook input has neither field (what a real session
                         would show if the 657 field names were wrong): judge must FAIL criterion 4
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


server = subprocess.Popen([entry['command'], *entry['args']], cwd=entry['cwd'], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True)
replies, lock, changed = {}, threading.Lock(), threading.Condition()


def read() -> None:
    for line in server.stdout:
        message = json.loads(line)
        with changed:
            if 'id' in message and 'method' not in message:
                replies[message['id']] = message
            changed.notify_all()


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


def call(conversation: str, tool: str, arguments: dict, **extra) -> dict | None:
    """The model calls one host tool; the user sees its result (or the hook's denial)."""
    event = {'conversationId': conversation, 'workspacePaths': [str(project)], 'stepIdx': len(lines),
             'toolCall': {'name': f'mcp_{plugin}_{server_key}_{tool}', 'args': arguments}, **extra}
    denied = [answer for answer in run_hooks('PreToolUse', event) if answer.get('decision') == 'deny']
    say(f'> {tool} {json.dumps(arguments)}')
    if denied:
        say(f'  PreToolUse denied: {denied[0].get("reason")}')
        return None
    result = rpc('tools/call', {'name': tool, 'arguments': arguments})['result']
    run_hooks('PostToolUse', event)
    say('  ' + json.dumps(result.get('structuredContent'), ensure_ascii=False))
    return result.get('structuredContent')


def execute(feature: str, **arguments) -> dict:
    return {'action': 'execute', 'feature': feature, 'arguments': arguments}


top, sub = str(uuid.uuid4()), str(uuid.uuid4())
rpc('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}})
listed = [tool['name'] for tool in rpc('tools/list', {})['result']['tools']]
say(f'(stand-in) tools listed by the server: {listed}')
run_hooks('SessionStart', {'conversationId': top, 'workspacePaths': [str(project)]})
call(top, 'subagents', {'action': 'discover'})
if plugin == 'graphtraj':
    call(top, 'tasks', {'action': 'discover'})
first = call(top, 'subagents', execute('create', runtime='claude', instruction='Reply with exactly: 659-one'))
call(top, 'subagents', execute('wait', agent=first['agent'], timeout_seconds=120))
call(top, 'subagents', execute('create', runtime='claude', instruction='Reply with exactly: 659-two'))
time.sleep(8)                                    # the user waits until the second child has ended
call(top, 'subagents', {'action': 'discover'})
call(top, 'subagents', execute('create', runtime='antigravity', instruction='Reply with exactly: 659-three'))
marks = {'rootConversationId': top, 'parentConversationId': top} if variant == 'good' else {}
run_hooks('SessionStart', {'conversationId': sub, 'workspacePaths': [str(project)], **marks})
say('(stand-in) native subagent (invoke_subagent) calls the host tool:')
call(sub, 'subagents', execute('create', runtime='claude', instruction='Reply with exactly: 659-sub'), **marks)
run_hooks('Stop', {'conversationId': sub, 'workspacePaths': [str(project)], **marks})
run_hooks('Stop', {'conversationId': top, 'workspacePaths': [str(project)]})
server.stdin.close()
server.wait(60)
session_file.write_text('\n'.join(lines) + '\n', encoding='utf-8')
print(f'stand-in session ({variant}) done: {len(lines)} lines, server exit {server.returncode}')
