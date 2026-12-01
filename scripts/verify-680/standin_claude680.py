"""REHEARSAL ONLY (Task 680): a stand-in `claude -p` for setup's probe. Never Claude Code.

It prints one stream-json init (model, apiKeySource none, a graphtraj subagents tool name) and one result with the
probe word. Any other prompt (the cross step's) answers that a stand-in cannot call MCP tools: the cross step
needs a real, verified Claude Code Main and is expected to FAIL in the rehearsal.
"""
import json
import re
import sys

prompt = sys.stdin.read()
word = re.search(r'READY-680', prompt)
if '--output-format' in sys.argv and sys.argv[sys.argv.index('--output-format') + 1] == 'stream-json':
    print(json.dumps({'type': 'system', 'subtype': 'init', 'session_id': 'stand-in', 'model': 'stand-in-model',
                      'apiKeySource': 'none', 'tools': ['Bash', 'mcp__graphtraj__subagents', 'mcp__graphtraj__tasks']}))
    print(json.dumps({'type': 'result', 'is_error': False, 'result': f'{word[0] if word else "?"} stand-in-model'}))
else:
    print('stand-in claude: no MCP call possible here')
