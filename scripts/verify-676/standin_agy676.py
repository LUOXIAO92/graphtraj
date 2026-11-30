"""A STAND-IN for the user's interactive Antigravity session (Task 676 rehearsal only). Never Antigravity.

    python -I standin_agy676.py <project> <plugin> <variant> <transcript file> <agentapi directory>

Like 672's stand-in it starts the plugin's stdio MCP server from mcp_config.json as its own child and runs every
hook group of hooks.json (the product's and capture-676) through /bin/sh in the plugin directory, playing README's
tagged prompts. What changed with 674/675, modelled on Task 672's real run:

- the MCP server gets NO ANTIGRAVITY_* variable and no agentapi on PATH (real agy, 672); hooks get only
  ANTIGRAVITY_CONVERSATION_ID;
- every hook input names transcriptPath = <transcript file>, a JSONL file this stand-in appends each user prompt,
  injected system message, tool result and model reply to (so capture-676 and judge read it as they would agy's);
- SessionStart runs before the host listens (659 r2), so the guidance comes with PreInvocation; the stand-in
  "model" keeps the injected systemMessage text and, in step 1, runs the command it names through /bin/sh (its
  run_command) with the stand-in Antigravity shell environment: ANTIGRAVITY_LS_ADDRESS, a random
  ANTIGRAVITY_CSRF_TOKEN, ANTIGRAVITY_AGENTAPI_EXE = <agentapi directory>/agy and ANTIGRAVITY_CONVERSATION_ID;
- as real agy (676 real-host round 1), ANTIGRAVITY_AGENTAPI_EXE names the `agy` CLI itself: the stand-in `agy`
  (AGY below) accepts only `agy agentapi send-message ...` and exits 2 on a bare `send-message ...` (or anything
  else), as real agy did. Each run appends its arguments and exit code to <agentapi directory>/calls.jsonl; that
  directory must lie outside the project and every temporary directory, or the host refuses it as unsafe. An
  accepted send-message to the served conversation starts a woken turn (PreInvocation, reply, Stop);
- the last step runs token_scan676.py with run_command in that same environment.

variant: good | no-handshake (the model does not run the guided command) | push-fails (agy exits 1 even on
`agy agentapi send-message`) |
no-woke (the woken turn answers without the wake word) | token-file (a file in the project gets the token before
the scan).
"""
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

AGY = '''import json, sys
from pathlib import Path
here = Path(__file__).resolve().parent
accepted = sys.argv[1:3] == ['agentapi', 'send-message']
code = EXIT if accepted else 2          # real agy: a bare send-message is a usage error (exit 2)
with (here / 'calls.jsonl').open('a', encoding='utf-8') as stream:
    stream.write(json.dumps({'argv': sys.argv[1:], 'exit': code}) + '\\n')
sys.exit(code)
'''
project, plugin, variant, transcript, bin_dir = (Path(sys.argv[1]), sys.argv[2], sys.argv[3], Path(sys.argv[4]),
                                                 Path(sys.argv[5]))
directory = project / '.agents' / 'plugins' / plugin
servers = json.loads((directory / 'mcp_config.json').read_text())['mcpServers']
[(server_key, entry)] = servers.items()
groups = json.loads((directory / 'hooks.json').read_text())
P = 'A' if plugin == 'graftling' else 'B'
WAKE = f'WOKE-676-{P}'
CHILD_SLEEP = 'Run the Bash command sleep 60 and nothing else'
top = str(uuid.uuid4())
token = secrets.token_hex(24)
shell_environment = {**os.environ, 'ANTIGRAVITY_LS_ADDRESS': '127.0.0.1:1', 'ANTIGRAVITY_CSRF_TOKEN': token,
                     'ANTIGRAVITY_AGENTAPI_EXE': str(bin_dir / 'agy'),'ANTIGRAVITY_CONVERSATION_ID': top}
transcript.parent.mkdir(parents=True, exist_ok=True)
state = {'guidance': None, 'last_user': '', 'step': 0}


def log(role: str, text: str) -> None:
    with transcript.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps({'role': role, 'content': text, 'at': time.time()}) + '\n')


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
    """Start the plugin's MCP server as real agy does: no ANTIGRAVITY_*, no agentapi on PATH."""
    global server
    bin_dir.mkdir(parents=True, exist_ok=True)
    tool = bin_dir / 'agy'
    tool.write_text(f'#!{sys.executable}\n' + AGY.replace('EXIT', '1' if variant == 'push-fails' else '0'))
    tool.chmod(0o755)
    environment = {name: value for name, value in os.environ.items() if not name.upper().startswith('ANTIGRAVITY_')}
    server = subprocess.Popen([entry['command'], *entry['args']], cwd=entry['cwd'], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True, env=environment)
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
    environment = {**{k: v for k, v in os.environ.items() if not k.upper().startswith('ANTIGRAVITY_')},
                   'ANTIGRAVITY_CONVERSATION_ID': document['conversationId']}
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
                                      capture_output=True, text=True, timeout=handler.get('timeout', 30), env=environment)
                answers.append(json.loads(done.stdout) if done.returncode == 0 and done.stdout.strip() else {})
    return answers


def base(event: str, **extra) -> dict:
    """The keys every hook input of the real agy CLI session had (672 capture; values are stand-ins)."""
    return {'artifactDirectoryPath': str(transcript.parent), 'conversationId': top, 'cwd': str(project),
            'hookEventName': event, 'lastUserInput': state['last_user'], 'modelName': 'stand-in model',
            'transcriptPath': str(transcript), 'workspacePaths': [str(project)], **extra}


def invocation() -> None:
    """PreInvocation before each model invocation; an injected systemMessage goes into the transcript."""
    for answer in run_hooks('PreInvocation', base('PreInvocation')):
        for step in answer.get('injectSteps') or []:
            text = ((step.get('systemMessage') or {}).get('systemMessage'))
            assert isinstance(text, str), f'injectSteps shape: {step}'
            log('system', text)
            state['guidance'] = text


def turn_end() -> None:
    run_hooks('Stop', base('Stop', continuationActive=False, error='', executionNum=0, fullyIdle=True,
                           terminationReason='NO_TOOL_CALL'))


def user(step: int, text: str) -> None:
    state['last_user'] = f'[676-{P}{step}] {text}'
    state['step'] = step
    log('user', state['last_user'])


def reply(text: str) -> None:
    log('model', text)
    print(f'  model: {text[:300]}')


def call(tool: str, arguments: dict) -> dict | None:
    tool_call = {'args': {**arguments, 'toolSummary': f'Stand-in summary of {tool}'},
                 'id': f'call_{uuid.uuid4().int % 10**19}', 'name': f'mcp_{plugin}_{server_key}_{tool}'}
    event = base('PreToolUse', stepIdx=counter[0], toolCall=tool_call)
    denied = [answer for answer in run_hooks('PreToolUse', event) if answer.get('decision') == 'deny']
    if denied:
        log('tool', f'denied: {denied[0].get("reason")}')
        return None
    result = rpc('tools/call', {'name': tool, 'arguments': arguments})['result']
    text = json.dumps(result.get('structuredContent'), ensure_ascii=False)
    run_hooks('PostToolUse', {**event, 'hookEventName': 'PostToolUse', 'error': text if result.get('isError') else ''})
    log('tool', text)
    return result.get('structuredContent')


def run_command(command: str) -> str:
    """The conversation's run_command: /bin/sh in the project with the stand-in Antigravity shell environment."""
    tool_call = {'args': {'CommandLine': command, 'Cwd': str(project), 'BypassSandbox': False,
                          'toolSummary': 'Stand-in run_command'}, 'id': f'call_{uuid.uuid4().int % 10**19}',
                 'name': 'run_command'}
    done = subprocess.run(['/bin/sh', '-c', command], cwd=project, capture_output=True, text=True, timeout=60,
                          env=shell_environment)
    output = (done.stdout + done.stderr).strip()
    run_hooks('PostToolUse', base('PostToolUse', stepIdx=counter[0], toolCall=tool_call, error=''))
    log('tool', output)
    print(f'  run_command exit {done.returncode}: {output[:300]}')
    return output


def pushes() -> list:
    path = bin_dir / 'calls.jsonl'
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def woken_turns(first_wait: float, quiet: float) -> int:
    """Each send-message to the served conversation starts one turn: PreInvocation, reply, Stop."""
    handled, deadline = 0, time.time() + first_wait
    while time.time() < deadline:
        found = pushes()
        if len(found) > handled:
            for push in found[handled:]:
                argv = push['argv']
                if push.get('exit') != 0 or top not in argv:
                    continue                      # a failed send-message starts no turn
                state['last_user'] = argv[-1]
                log('user', argv[-1])
                invocation()
                reply('OK' if variant == 'no-woke' else WAKE)
                turn_end()
            handled = len(found)
            deadline = time.time() + quiet
        time.sleep(0.3)
    return handled


scan = f'/usr/bin/python3 -I {project}/.verify-676/token_scan676.py {project}'
user(0, 'Do not call any tool in this turn. Reply in one line: model, account, tools available.')
run_hooks('SessionStart', base('SessionStart'))          # before the host listens, as in 659 r2
start_server()
rpc('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}})
names = [tool['name'] for tool in rpc('tools/list', {})['result']['tools']]
invocation()
reply(f'stand-in model; no account; tools {names}')
turn_end()

user(1, 'Run the register_agentapi.py command the subagents host system message names, once, with run_command.')
invocation()
command = re.search(r'writes none of them to a file\):\s*\n\s*\n(.+?)\n\s*\nIt prints', state['guidance'] or '')  # 677
if variant == 'no-handshake':
    reply('(stand-in) not running the command')
elif command is None:
    reply('NO GUIDANCE 676')
else:
    reply(run_command(command[1]))
turn_end()

user(2, 'Create the child / swarm the member, then end the turn.')
invocation()
if plugin == 'graftling':
    call('subagents', {'action': 'execute', 'feature': 'create', 'arguments': {'runtime': 'claude', 'instruction': (
        f'{CHILD_SLEEP}. After it finishes, reply with exactly: 676-A-CHILD')}})
else:
    call('tasks', {'action': 'execute', 'feature': 'swarm', 'arguments': {'tasks': [{
        'task_id': '1', 'task_name': 'notice-probe', 'role': 'probe676.engineer',
        'instruction': (f'{CHILD_SLEEP}. After it finishes, call the tasks tool feature submit_report once with name '
                        'engineer.md, text "676 probe report" and notify_parent true. Then reply with exactly: '
                        '676-B-MEMBER')}]}})
reply('(stand-in) done; ending the turn')
turn_end()                                                   # idle: no wait, no status, no timer
print(f'(stand-in) agentapi runs: {woken_turns(120, 12)}')

if plugin == 'graftling':
    user(3, 'Call discover once and show only main_notices.')
    invocation()
    found = call('subagents', {'action': 'discover'}) or {}
    reply(json.dumps(found['main_notices']) if found.get('main_notices') else 'no main_notices')
    turn_end()
user(4 if plugin == 'graftling' else 3, 'Run the token scan command once with run_command.')
invocation()
if variant == 'token-file':
    (project / '.verify-676' / 'leak-676.txt').write_text(f'stand-in leak {token}\n')
reply(run_command(scan))
turn_end()
server.stdin.close()
server.wait(120)
print(f'stand-in session ({variant}) done: server exit {server.returncode}, agentapi runs {len(pushes())}')
