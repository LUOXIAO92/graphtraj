"""REHEARSAL ONLY (Task 680): what the stand-in `agy` runs for a GraphTraj completion checker. Never agy.

The rehearsal's stand-in agy wrapper runs this file instead of tests/agy_acp_standin.py when
GRAPHTRAJ_ANTIGRAVITY_FINALIZE_CHECKER is set. Minimal ACP over stdio: initialize, session/new (models whose ids end
with a thinking level), session/set_model, session/set_config_option, session/prompt -> (as the real agy did in
680's run 2) a session/request_permission of kind "read" for the project's probe-680.txt, answered by the checker
and recorded in <state>/checker-permissions.jsonl; when it is allowed, one agent_message_chunk
holding a JSON verdict (refused: no text, as real agy) and an end_turn result with agy-shaped usage. The verdicts follow <state>/verdicts: the
first check is actionable (Task 1), every later one completed.
"""
import json
import sys
import uuid
from pathlib import Path

state = Path(sys.argv[sys.argv.index('--state') + 1])
state.mkdir(parents=True, exist_ok=True)
counter = state / 'checker-count'
count = int(counter.read_text()) if counter.is_file() else 0
counter.write_text(str(count + 1))
models = [{'modelId': f'standin-check-{level}', 'name': level} for level in ('low', 'high')]


def send(message):
    sys.stdout.write(json.dumps(message) + '\n')
    sys.stdout.flush()


session = str(uuid.uuid4())
for line in sys.stdin:
    message = json.loads(line)
    method, identity = message.get('method'), message.get('id')
    if identity is None:
        continue
    if method is None and identity == 'perm-read':
        with (state / 'checker-permissions.jsonl').open('a') as stream:
            stream.write(json.dumps(message.get('result')) + '\n')
        allowed = ((message.get('result') or {}).get('outcome') or {}).get('optionId') == 'allow'
        method, identity = 'verdict', pending

    if method == 'initialize':
        send({'jsonrpc': '2.0', 'id': identity, 'result': {'protocolVersion': 1, 'agentCapabilities': {}}})
    elif method == 'session/new':
        send({'jsonrpc': '2.0', 'id': identity, 'result': {'sessionId': session, 'models': {
            'currentModelId': 'standin-check-high', 'availableModels': models}}})
    elif method in ('session/set_model', 'session/set_config_option'):
        send({'jsonrpc': '2.0', 'id': identity, 'result': {}})
    elif method == 'session/prompt':
        pending = identity
        send({'jsonrpc': '2.0', 'id': 'perm-read', 'method': 'session/request_permission', 'params': {
            'sessionId': session, 'toolCall': {'toolCallId': 'call_read', 'kind': 'read', 'title': 'Read probe-680.txt'},
            'options': [{'optionId': 'allow', 'name': 'Allow', 'kind': 'allow_once'},
                        {'optionId': 'deny', 'name': 'Deny', 'kind': 'reject_once'}]}})
    elif method == 'verdict':
        verdict = ({'status': 'actionable', 'conclusion': 'Main must continue.', 'reason': 'Task 1 is not done.',
                    'nodes': ['1']} if count == 0 else
                   {'status': 'completed', 'conclusion': 'Done.', 'reason': 'probe-680.txt holds DONE-680.', 'nodes': []})
        if allowed:   # refused, the real agy ended its turn with no text (680 run 2)
            send({'jsonrpc': '2.0', 'method': 'session/update', 'params': {'sessionId': session, 'update': {
                'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': json.dumps(verdict)}}}})
        send({'jsonrpc': '2.0', 'id': identity, 'result': {'stopReason': 'end_turn', 'usage': {
            'inputTokens': 900, 'cachedReadTokens': 100, 'outputTokens': 40, 'thoughtTokens': 10, 'totalTokens': 1040}}})
    else:
        send({'jsonrpc': '2.0', 'id': identity, 'error': {'code': -32601, 'message': 'not offered'}})
