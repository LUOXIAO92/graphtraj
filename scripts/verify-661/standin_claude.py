"""REHEARSAL ONLY: a stand-in for the `claude` CLI. Nothing it prints is acceptance evidence.

It answers `--version`, a one-line `-p` (stream-json init and result), an interactive start (prints a note and
exits), and `standin-turn <project> <C|F>`: the rehearsal's stand-in for the USER's line in an interactive Main.
That turn starts the project's own .mcp.json server (the candidate's graphtraj-mcp), calls the tasks tool's
task_graph with the step's arguments over MCP stdio, and writes native-like transcript records under
$STANDIN_HOME/projects/<project slug>/<session>.jsonl. A result over STANDIN_LIMIT characters (default 100000) is
saved to <session>/tool-results/<id>.txt with a notice, as Claude Code does for an over-limit result.
What it cannot prove: Claude Code's real display limit, its real record shapes, and the model choosing the call.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

MODEL = 'claude-opus-5-5'
HOME = Path(os.environ.get('STANDIN_HOME', '/tmp/standin-claude-home'))
LIMIT = int(os.environ.get('STANDIN_LIMIT', '100000'))
ARGUMENTS = {'C': {'view': 'current', 'details': ['660']}, 'F': {'view': 'full'}}


def stamp() -> str:
    return time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime())


def append(path: Path, session: str, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a') as stream:
        stream.write(json.dumps({'sessionId': session, 'isSidechain': False, 'uuid': str(uuid.uuid4()),
                                 'timestamp': stamp(), **record}) + '\n')


def mcp_call(project: Path, arguments: dict) -> dict:
    entry = json.loads((project / '.mcp.json').read_text())['mcpServers']['graphtraj']
    server = subprocess.Popen([entry['command'], *entry.get('args', [])], cwd=project, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True)

    def send(message: dict) -> None:
        server.stdin.write(json.dumps(message) + '\n')
        server.stdin.flush()

    def answer(request_id: int) -> dict:
        while True:
            line = server.stdout.readline()
            if not line:
                raise SystemExit('stand-in: the MCP server closed')
            message = json.loads(line)
            if message.get('id') == request_id:
                return message

    send({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
        'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'standin', 'version': '0'}}})
    answer(1)
    send({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
    send({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {
        'name': 'tasks', 'arguments': {'action': 'execute', 'feature': 'task_graph', 'arguments': arguments}}})
    reply = answer(2)['result']
    server.stdin.close()
    server.wait(timeout=30)
    return reply


def turn(project: Path, step: str) -> None:
    project = project.resolve()
    session = str(uuid.uuid4())
    folder = HOME / 'projects' / re.sub(r'[^A-Za-z0-9]', '-', str(project))
    transcript = folder / f'{session}.jsonl'
    append(transcript, session, {'type': 'user', 'cwd': str(project),
                                 'message': {'role': 'user', 'content': f'(stand-in USER line for step {step})'}})
    use = 'toolu_' + uuid.uuid4().hex[:24]
    call = {'action': 'execute', 'feature': 'task_graph', 'arguments': ARGUMENTS[step]}
    append(transcript, session, {'type': 'assistant', 'message': {'model': MODEL, 'role': 'assistant', 'content': [
        {'type': 'tool_use', 'id': use, 'name': 'mcp__graphtraj__tasks', 'input': call}]}})
    reply = mcp_call(project, ARGUMENTS[step])
    text = '\n'.join(part.get('text', '') for part in reply.get('content', []))
    if len(text) > LIMIT:
        saved = folder / session / 'tool-results' / f'{use}.txt'
        saved.parent.mkdir(parents=True, exist_ok=True)
        saved.write_text(text)
        text = (f'<persisted-output>\nOutput too large ({len(text) / 1024:.1f}KB). Full output saved to: {saved}\n'
                f'</persisted-output>')
    append(transcript, session, {'type': 'user', 'message': {'role': 'user', 'content': [
        {'type': 'tool_result', 'tool_use_id': use, 'content': [{'type': 'text', 'text': text}],
         'is_error': bool(reply.get('isError'))}]}})
    append(transcript, session, {'type': 'assistant', 'message': {'model': MODEL, 'role': 'assistant', 'content': [
        {'type': 'text', 'text': 'Stand-in answer: the call returned.'}]}})
    print(f'stand-in turn {step}: {transcript}')


def main(argv: list[str]) -> int:
    if argv[:1] == ['--version']:
        print('0.0.0 (stand-in Claude Code)')
        return 0
    if argv[:1] == ['standin-turn']:
        turn(Path(argv[1]), argv[2])
        return 0
    if '-p' in argv:
        sys.stdin.read()
        session = str(uuid.uuid4())
        print(json.dumps({'type': 'system', 'subtype': 'init', 'session_id': session, 'model': MODEL,
                          'apiKeySource': 'none', 'claude_code_version': '0.0.0 (stand-in)'}))
        print(json.dumps({'type': 'result', 'is_error': False, 'session_id': session,
                          'result': f'{MODEL}; stand-in, no login'}))
        return 0
    print('stand-in claude: no interactive session in a rehearsal')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
