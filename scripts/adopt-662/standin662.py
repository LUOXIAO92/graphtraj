"""REHEARSAL ONLY: a stand-in for the Claude Main's M[b] turn. Nothing it writes is acceptance evidence.

  standin662.py <transcript.jsonl> <session> <project> <graphtraj-mcp> <inline|saved> [saved dir]

It calls the REAL graphtraj-mcp of the (fake) production with tasks task_graph and DEFAULT arguments {} over MCP
stdio from <project>, and appends native-like records to the Main's transcript: ToolSearch select:, a subagents
status call (fixture result), the task_graph call (main-chain assistant tool_use, millisecond timestamp) preceded,
as the real session did (661 correction 2), by an UNTIMED api-request-blob carrying the same tool_use, its
tool_result and Main's answer, then an untimed last-prompt record.
inline: the tool_result holds the returned document as text.
saved (FIXTURE): the result is written to <saved dir>/tool-results/<id>.txt and the tool_result holds only Claude
Code's over-limit notice naming that file, followed by a period (661's SAVED pattern took that period into the path).
It cannot prove Claude Code's real display limit, its real record shapes or the model choosing the call.
"""
import json
from pathlib import Path
import subprocess
import sys
import time
import uuid


def stamp() -> str:
    now = time.time()
    return time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(now)) + f'.{int(now % 1 * 1000):03d}Z'


def mcp_call(project: Path, server: str, arguments: dict) -> str:
    proc = subprocess.Popen([server], cwd=project, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def send(message: dict) -> None:
        proc.stdin.write(json.dumps(message) + '\n')
        proc.stdin.flush()

    def answer(request_id: int) -> dict:
        while True:
            line = proc.stdout.readline()
            if not line:
                raise SystemExit('stand-in: the MCP server closed')
            message = json.loads(line)
            if message.get('id') == request_id:
                return message

    send({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
        'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'standin662', 'version': '0'}}})
    answer(1)
    send({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
    send({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {
        'name': 'tasks', 'arguments': {'action': 'execute', 'feature': 'task_graph', 'arguments': arguments}}})
    reply = answer(2)['result']
    proc.stdin.close()
    proc.wait(timeout=30)
    return '\n'.join(part.get('text', '') for part in reply.get('content', []))


def main(argv: list[str]) -> int:
    transcript, session, project, server, mode = Path(argv[0]), argv[1], Path(argv[2]), argv[3], argv[4]
    lines = []

    def rec(kind: str, content: list, timed: bool = True) -> None:
        record = {'type': kind, 'sessionId': session, 'isSidechain': False, 'uuid': str(uuid.uuid4()),
                  'message': ({'model': 'claude-opus-5-5', 'role': 'assistant', 'content': content} if kind == 'assistant'
                              else {'role': 'user', 'content': content})}
        if timed:
            record['timestamp'] = stamp()
        lines.append(record)

    def call(name: str, tool_input: dict, result: str) -> None:
        use = {'type': 'tool_use', 'id': 'toolu_' + uuid.uuid4().hex[:20], 'name': name, 'input': tool_input}
        lines.append({'type': 'api-request-blob', 'blob': {'messages': [{'role': 'assistant', 'content': [use]}]}})
        rec('assistant', [use])
        rec('user', [{'type': 'tool_result', 'tool_use_id': use['id'], 'content': [{'type': 'text', 'text': result}]}])

    call('ToolSearch', {'query': 'select:mcp__graphtraj__tasks', 'max_results': 1}, '(stand-in)')
    call('mcp__graphtraj__subagents', {'action': 'execute', 'feature': 'status', 'arguments': {}},
         '{"agents": []} (stand-in fixture)')
    text = mcp_call(project, server, {})
    if mode == 'saved':
        saved = Path(argv[5]) / 'tool-results' / f'{uuid.uuid4().hex[:9]}.txt'
        saved.parent.mkdir(parents=True, exist_ok=True)
        saved.write_text(text)
        text = (f'<persisted-output>\nOutput too large ({len(text) / 1024:.1f}KB). Full output saved to {saved}.\n'
                f'Preview (first 2KB):\n{text[:2000]}\n</persisted-output>')
    call('mcp__graphtraj__tasks', {'action': 'execute', 'feature': 'task_graph', 'arguments': {}}, text)
    rec('assistant', [{'type': 'text', 'text': f'task_graph: no error, {mode} (stand-in answer)'}])
    lines.append({'type': 'last-prompt', 'lastPrompt': 'M[b] task_graph with default arguments (stand-in)'})
    with transcript.open('a') as stream:
        for line in lines:
            stream.write(json.dumps(line) + '\n')
    print(f'stand-in M[b] ({mode}): {len(text.encode())} bytes in the tool_result; {len(lines)} records appended')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
