"""REHEARSAL ONLY (Task 676): one more prompt, and setup's `claude -p` probe, for GraphTraj's controlled
Claude CLI peer. Never Claude Code. A `-p` run prints one stream-json init (model, apiKeySource none) and result.

rehearse.zsh builds the stand-in `claude` as this file followed by GraphTraj's tests/claude_cli_fixture.py, with
one branch ``elif standin676(text): pass`` added before the peer's ``helper-stop`` branch. A prompt holding
"sleep 60" and a 676 reply word stands in for the README's child and member instructions: it waits
STANDIN676_SLEEP seconds (default 60) instead of a Bash tool call, then, when the prompt names submit_report,
calls the tasks tool's submit_report (name engineer.md, notify_parent true) through the MCP server its
--mcp-config names, as a member would, and replies the word. ``args`` and ``result`` are the peer's own.
"""
import json as _json
import os as _os
import re as _re
import subprocess as _subprocess
import time as _time


import sys as _sys

if '-p' in _sys.argv:
    # setup's claude -p probe: one init (the --model given, or the stand-in default) and one result
    _prompt = _sys.stdin.read()
    _word = _re.search(r'READY-676-[GT]', _prompt)
    _model = _sys.argv[_sys.argv.index('--model') + 1] if '--model' in _sys.argv else 'stand-in-default-model'
    print(_json.dumps({'type': 'system', 'subtype': 'init', 'session_id': 'stand-in', 'model': _model,
                       'apiKeySource': 'none'}))
    print(_json.dumps({'type': 'result', 'is_error': False, 'result': f'{_word[0] if _word else "?"} {_model}'}))
    raise SystemExit


def standin676(text: str) -> bool:
    """Play the 676 child or member prompt; False for any other prompt."""
    word = _re.search(r'reply with exactly: (676-[A-Z]-[A-Z]+)', text)
    if 'sleep 60' not in text or word is None:
        return False
    _time.sleep(float(_os.environ.get('STANDIN676_SLEEP', '60')))
    if 'submit_report' in text:
        servers = _json.loads(args[args.index('--mcp-config') + 1])['mcpServers']   # noqa: F821 - the peer's
        command = next(iter(servers.values()))
        query = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'tasks', 'arguments': {
            'action': 'execute', 'feature': 'submit_report',
            'arguments': {'name': 'engineer.md', 'text': '676 probe report', 'notify_parent': True}}}}
        with _subprocess.Popen([command['command'], *command.get('args', [])], stdin=_subprocess.PIPE,
                               stdout=_subprocess.PIPE, stderr=_subprocess.DEVNULL, text=True,
                               env={**_os.environ, **command.get('env', {})}) as bridge:
            bridge.stdin.write(_json.dumps(query) + '\n')
            bridge.stdin.flush()
            answer = bridge.stdout.readline()
            bridge.stdin.close()
            bridge.wait()
        with open(_os.path.join(_os.environ['CLAUDE_FIXTURE_HOME'], 'standin676-report.jsonl'), 'a') as stream:
            stream.write(answer.strip() + '\n')
    result(word[1])   # noqa: F821 - the peer's
    return True
