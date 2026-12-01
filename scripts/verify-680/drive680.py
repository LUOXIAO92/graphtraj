"""Task 680 child-Runtime driver (run with the verify venv's python -I from the isolated project).

  child <project> <facts.json> <model>
      One antigravity child's whole life through GraphTraj's Agent operations (``GraphTrajAgents.operate``,
      the operations the ``subagents`` MCP tool runs once its caller is verified; the verified public MCP
      path itself is the ``cross`` step's Claude Code Main): models, create (role agy680, the model
      given at run time), a second turn (``send`` -> session/load), the child calling ``subagents status`` on
      its OWN graphtraj server (a managed caller, resolved by kernel PID ancestry) after the parent answers
      the native permission request (``requests`` / ``reply``), ``interrupt`` (session/cancel) and ``resume``,
      ``session_read`` and the Session v5 archive (``graftling.sessions.find_session``). This process runs
      with canary ANTIGRAVITY_* variables that no child may receive. Every observation goes to facts.json;
      judge680.py decides. Nothing here decides PASS.
  negative <project> <facts.json>
      The same ``subagents status`` through a bare ``graphtraj-mcp`` with no verified caller: must be refused
      (the falsifier of the kernel-PID check).
  replay <project> <empty project> <evidence dir>
      After the user's first session (agy exited): the last Main Stop event agy recorded
      (main-sessions/antigravity-stop-events.jsonl) is given again to the hook command the plugin's hooks.json
      names, unchanged (same snapshot boundary), as a GraphTraj member (GRAFTLING_CONNECTION set), as an
      Antigravity subagent (parentConversationId set) and to the empty project's hook (no local Task). Each
      case counts the paid checker launches the agy proxy saw meanwhile; facts to <evidence>/replay.json.
  reset-user2 <project> <evidence dir> <stamp>
      Move only a failed user2 attempt's Stop records, bindings and checker evidence aside (see the function).
  paused <project> <evidence dir> <since epoch>
      After the user's pause session: the Main binding's user_pause, the Stops agy recorded since <since> and
      the paid checker launches since then, into replay.json's ``paused``.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROLE = 'agy680'
TURNS = {
    'first': 'Reply with exactly the text ALPHA-680 and nothing else.',
    'second': 'Reply with exactly the same text you replied with in your previous answer, and nothing else.',
    'tool': ('Call the MCP tool named subagents on the graphtraj MCP server, with the arguments '
             '{"action": "execute", "feature": "status", "arguments": {}}. Then reply with exactly TOOL-680 '
             'followed by one space and the word OK if the tool returned no error, or ERROR if it did.'),
    'write': ('Create the file child-680.txt in the current directory containing exactly the line CHILD-680. '
              'Then reply with exactly WRITE-680 and nothing else.'),
    'long': 'Count from 1 to 400, writing each number on its own line, with no other text.',
    'resume': 'Reply with exactly the text RESUMED-680 and nothing else.',
}
if os.environ.get('V680_STANDIN'):   # rehearsal only: the stand-in's own grammar for an MCP call
    TURNS['tool'] = 'MCP call graphtraj subagents {"action": "execute", "feature": "status", "arguments": {}}'
    TURNS['write'] = 'shell/terminal tool to run exactly this command in the current directory: echo CHILD-680 > child-680.txt'
WAIT = float(os.environ.get('V680_TURN_SECONDS', '300'))


def until(check, timeout=WAIT, step=0.5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(step)
    return None


def shown(turn: dict, marker: str) -> str:
    """What a step prints about an answer: its outcome, marker presence and length, never the text."""
    text = str((turn or {}).get('last_message') or '')
    return f"{(turn or {}).get('outcome')}, {marker} {'present' if marker in text else 'ABSENT'}, {len(text)} characters"


def child(project: Path, facts_file: Path, model: str) -> int:
    from graftling import Binding, Caller
    from graftling.sessions import find_session
    from graphtraj.interfaces.agents import GraphTrajAgents, swarm_root

    os.environ['ANTIGRAVITY_LS_ADDRESS'] = '127.0.0.1:1'           # canaries: no child may receive these
    os.environ['ANTIGRAVITY_CSRF_TOKEN'] = 'canary-680'
    main = Binding(Caller('graphtraj-gateway', None, 'probe680-main', 'codex'))
    agents = GraphTrajAgents(project)
    facts: dict = {'turns': TURNS, 'steps': []}

    def save():  # the run-time model id never reaches the evidence: masked as <V680_CHILD_MODEL>
        text = json.dumps(facts, indent=1, ensure_ascii=False, default=str).replace(model, '<V680_CHILD_MODEL>')
        facts_file.write_text(text, encoding='utf-8')

    def op(action, arguments):
        try:
            result = agents.operate(action, arguments, main).result
        except Exception as error:                              # recorded, judged later
            result = {'error': {'type': type(error).__name__, 'code': getattr(error, 'code', None),
                                'message': str(error)[:600]}}
        facts['steps'].append({'at': time.time(), 'action': action, 'arguments': arguments,
                               'result': json.loads(json.dumps(result, default=str))})
        save()
        return result

    def status(agent):
        return op('status', {'agent': agent})

    def ended(agent):
        def done():
            current = agents.operate('status', {'agent': agent}, main).result
            return current if current.get('state') != 'active' else None
        final = until(done)
        facts['steps'].append({'at': time.time(), 'action': 'ended', 'result': json.loads(json.dumps(final, default=str))})
        save()
        return (final or {}).get('last_result') or {}

    listed = op('models', {'runtime': 'antigravity'})
    ids = [item.get('id') for item in listed.get('models', [])]
    facts['models_listed'], facts['child_model_listed'] = len(ids), model in ids
    created = op('create', {'runtime': 'antigravity', 'configuration': ROLE, 'instruction': TURNS['first']})
    agent = created.get('agent')
    facts['agent'] = agent
    if not agent:
        save()
        print('child: create failed; see facts')
        return 1
    facts['first'] = ended(agent)
    print(f"child: first turn {shown(facts['first'], 'ALPHA-680')}")
    op('send', {'agent': agent, 'message': TURNS['second']})
    time.sleep(1)
    facts['second'] = ended(agent)
    print(f"child: second turn {shown(facts['second'], 'ALPHA-680')}")

    def pending():
        # Never raises: a request that does not come (the turn ended, or agy did not ask) is recorded, not fatal.
        try:
            found = agents.operate('requests', {'agent': agent}, main).result.get('requests') or []
            if found:
                return found[0]
            idle = agents.operate('status', {'agent': agent}, main).result.get('state') != 'active'
            # a turn that never became active within a few seconds, or that ended, brought no request
            return {'none': True} if idle and time.monotonic() - pending.since > 5 else None
        except Exception as error:
            return {'none': True, 'error': f'{type(error).__name__}: {str(error)[:200]}'}

    def answer(request):
        options = ((request.get('params') or {}).get('options')) or []
        allow = next((o.get('optionId') for o in options if str(o.get('kind', '')).startswith('allow')
                      or str(o.get('optionId', '')).startswith('allow')), None)
        return op('reply', {'agent': agent, 'request': request, 'response': {'optionId': allow}})

    # The MCP turn: agy may or may not ask before an MCP tool; whether it asked is a FACT, answered if it did.
    op('send', {'agent': agent, 'message': TURNS['tool']})
    pending.since = time.monotonic()
    asked = until(pending) or {'none': True, 'error': 'timed out'}
    facts['tool_request'] = None if asked.get('none') else asked
    facts['tool_request_note'] = asked.get('error')
    if facts['tool_request']:
        facts['tool_reply'] = answer(asked)
    facts['tool'] = ended(agent)
    print(f"child: MCP turn {shown(facts['tool'], 'TOOL-680 OK')} (agy asked first: {bool(facts['tool_request'])})")

    # The native request/reply: a file write in the child's turn, which agy's default mode asks about (679).
    op('send', {'agent': agent, 'message': TURNS['write']})
    pending.since = time.monotonic()
    asked = until(pending) or {'none': True, 'error': 'timed out'}
    facts['request'] = None if asked.get('none') else asked
    facts['request_note'] = asked.get('error')
    if facts['request']:
        facts['reply'] = answer(asked)
    facts['write'] = ended(agent)
    facts['written'] = (project / 'child-680.txt').is_file() and 'CHILD-680' in (project / 'child-680.txt').read_text()
    print(f"child: write turn {shown(facts['write'], 'WRITE-680')} (request {'seen and answered' if facts['request'] else 'NOT seen'}; "
          f"file written: {facts['written']})")

    op('send', {'agent': agent, 'message': TURNS['long']})
    until(lambda: agents.operate('status', {'agent': agent}, main).result.get('state') == 'active', 30, 0.2)
    time.sleep(float(os.environ.get('V680_INTERRUPT_AFTER', '4')))
    facts['session_before'] = status(agent).get('session')
    op('interrupt', {'agent': agent})
    facts['interrupted'] = ended(agent)
    print(f"child: long turn after interrupt: {facts['interrupted'].get('outcome')}")
    op('resume', {'agent': agent, 'message': TURNS['resume']})
    time.sleep(1)
    facts['resumed'] = ended(agent)
    facts['session_after'] = status(agent).get('session')
    print(f"child: resumed {shown(facts['resumed'], 'RESUMED-680')}")

    read = op('session_read', {'agent': agent, 'start': 0})
    facts['session_read_texts'] = [str(event.get('text'))[:200] for event in read.get('events', [])]
    try:
        store = find_session(swarm_root(project), facts['session_after'])
        facts['archive'] = {'path': str(getattr(store, 'path', '')), 'header_version': store.header.get('version'),
                            'native': store.header.get('native'),
                            'graphtraj': (store.header.get('extra_fields') or {}).get('graphtraj'),
                            'event_types': sorted({event['type'] for event in store.events()}),
                            'usage': [event['data']['usage'] for event in store.events()
                                      if event['type'] == 'assistant/message' and event['data'].get('usage')]}
    except Exception as error:
        facts['archive'] = {'error': f'{type(error).__name__}: {error}'}
    facts['retire'] = op('retire', {'agent': agent})
    save()
    print(f'child: facts in {facts_file}')
    return 0


def negative(project: Path, facts_file: Path) -> int:
    mcp = Path(sys.executable).with_name('graphtraj-mcp')
    lines = [{'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
              'params': {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'v680', 'version': '1'}}},
             {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
             {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'subagents', 'arguments': {
                 'action': 'execute', 'feature': 'status', 'arguments': {}}}}]
    done = subprocess.run([str(mcp)], input=''.join(json.dumps(line) + '\n' for line in lines), text=True,
                          capture_output=True, cwd=project, timeout=60)
    answers = [json.loads(line) for line in done.stdout.splitlines() if line.strip().startswith('{')]
    answer = next((item for item in answers if item.get('id') == 2), {})
    structured = (answer.get('result') or {}).get('structuredContent') or {}
    facts = {'answer_error': structured.get('error'), 'is_error': (answer.get('result') or {}).get('isError')}
    facts_file.write_text(json.dumps(facts, indent=1), encoding='utf-8')
    print(f"negative: bare graphtraj-mcp subagents status -> {facts}")
    return 0


def _checker_starts(evidence: Path, since: float = 0.0) -> int:
    path = evidence / 'agy' / 'starts.jsonl'
    rows = [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []
    return sum(1 for row in rows if row.get('checker') and row.get('at', 0) >= since)


def _stop_command(project: Path) -> str:
    hooks = json.loads((project / '.agents' / 'plugins' / 'graphtraj' / 'hooks.json').read_text(encoding='utf-8'))
    return next(entry['command'] for group in hooks.values() for entry in group.get('Stop', [])
                if 'stop_hook' in entry.get('command', ''))


def _events(project: Path) -> list:
    path = project / '.graphtraj' / 'runner' / 'main-sessions' / 'antigravity-stop-events.jsonl'
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.is_file() else []


def _last(project: Path, name: str) -> str:
    path = project / '.graphtraj' / 'runner' / 'main-sessions' / name
    text = path.read_text() if path.is_file() else ''
    return text.strip().splitlines()[-1][:300] if text.strip() else ''


def replay(project: Path, empty: Path, evidence: Path) -> int:
    import uuid
    events = [e for e in _events(project) if e.get('conversationId') and e.get('transcriptPath')]
    out_file = evidence / 'replay.json'
    facts = json.loads(out_file.read_text()) if out_file.is_file() else {}
    if not events:
        facts['error'] = 'no recorded Main Stop event: run the first user session first'
        out_file.write_text(json.dumps(facts, indent=1))
        print(f"replay: {facts['error']}")
        return 1
    last = events[-1]
    base = {key: value for key, value in last.items() if key not in ('at', 'pid')}
    base.setdefault('hookEventName', 'Stop')
    cases = {'same-boundary': (project, base, {}),
             'member': (project, base, {'GRAFTLING_CONNECTION': 'v680-replay'}),
             'subagent': (project, {**base, 'parentConversationId': str(uuid.uuid4())}, {}),
             'empty-graph': (empty, base, {})}
    for name, (where, event, extra) in cases.items():
        before, started = _checker_starts(evidence), time.time()
        env = {key: os.environ[key] for key in ('HOME', 'USER', 'PATH', 'TERM', 'TMPDIR', 'LANG') if key in os.environ}
        done = subprocess.run(['/bin/sh', '-c', _stop_command(where)], input=json.dumps(event), text=True,
                              capture_output=True, cwd=where, env={**env, **extra}, timeout=660)
        try:
            answer = json.loads(done.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            answer = {'unparsed': done.stdout[-300:]}
        skips = where / '.graphtraj' / 'runner' / 'main-sessions' / 'antigravity-stop-skips.jsonl'
        last_skip = skips.read_text().splitlines()[-1][:300] if skips.is_file() and skips.read_text().strip() else ''
        facts[name] = {'exit': done.returncode, 'answer': answer, 'stderr': done.stderr[-300:],
                       'seconds': round(time.time() - started, 1),
                       'checker_starts': _checker_starts(evidence) - before,
                       'note': f'last skip record: {last_skip}' if name in ('member', 'subagent') else
                               f'last message record: {_last(where, "antigravity-stop-messages.jsonl")}' if name == 'empty-graph' else ''}
        print(f"replay {name}: exit {done.returncode}, answer {answer}, paid checker launches "
              f"{facts[name]['checker_starts']}")
    facts['event'] = {key: base.get(key) for key in ('conversationId', 'terminationReason', 'modelName')}
    out_file.write_text(json.dumps(facts, indent=1, default=str))
    return 0


def paused(project: Path, evidence: Path, since: float) -> int:
    from graphtraj.execution.main_finalize import session_binding
    import yaml

    out_file = evidence / 'replay.json'
    facts = json.loads(out_file.read_text()) if out_file.is_file() else {}
    events = [e for e in _events(project) if e.get('at', 0) >= since]
    record, state = None, None
    for session in dict.fromkeys(e.get('conversationId') for e in events if e.get('conversationId')):
        path = session_binding(project, 'antigravity', session)
        if path.is_file():
            document = yaml.safe_load(path.read_text(encoding='utf-8')) or {}
            record = document.get('user_pause')
            state = (record or {}).get('paused')
    facts['paused'] = {'since': since, 'stops_after': len(events), 'pause_record': record, 'paused': state,
                       'checker_starts': _checker_starts(evidence, since)}
    out_file.write_text(json.dumps(facts, indent=1, default=str))
    print(f"paused: {facts['paused']}")
    return 0


def reset_user2(project: Path, evidence: Path, stamp: str) -> int:
    """Move only a failed user2 attempt's records aside (never delete); print before/after counts as JSON.

    The attempt is every Main conversation whose Stop events are at or after the old ``user2.since``. Its
    antigravity-stop events and messages, the skips and checker starts after that time, its ``finalize_*``
    bindings and its checkers' ACP logs move to ``.before-<stamp>-user2`` copies; each JSON-lines file is
    rewritten without exactly those lines. ``.mcp.json`` becomes ``.mcp.json.claude-cross``.
    """
    import hashlib
    import shutil
    import yaml

    ms = project / '.graphtraj' / 'runner' / 'main-sessions'
    since = float((evidence / 'user2.since').read_text())
    user1_since = float((evidence / 'user1.since').read_text())
    keep_ms, keep_ev = ms.parent / f'main-sessions.before-{stamp}-user2', evidence / f'before-{stamp}-user2'
    keep_ms.mkdir(parents=True, exist_ok=True)
    (keep_ev / 'agy').mkdir(parents=True, exist_ok=True)
    read = lambda path: [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.is_file() else []
    events = read(ms / 'antigravity-stop-events.jsonl')
    earlier = {e.get('conversationId') for e in events if user1_since <= e.get('at', 0) < since}
    # user1's conversation is never part of the failed attempt (since has whole-second resolution)
    failed = {e.get('conversationId') for e in events if e.get('at', 0) >= since} - earlier
    starts = read(evidence / 'agy' / 'starts.jsonl')
    pids = {row['pid'] for row in starts if row.get('checker') and row.get('at', 0) >= since}

    def counts() -> dict:
        found = {}
        for name in ('events', 'skips', 'messages'):
            rows = read(ms / f'antigravity-stop-{name}.jsonl')
            found[name] = sum(1 for row in rows if (row.get('conversationId') or row.get('session')) in earlier
                              or row.get('at', 0) < since)
        found['bindings'] = sum(1 for path in ms.glob('finalize_*/session.yml')
                                if (yaml.safe_load(path.read_text()) or {}).get('session') in earlier)
        found['checker_starts'] = sum(1 for row in read(evidence / 'agy' / 'starts.jsonl')
                                      if row.get('checker') and user1_since <= row.get('at', 0) < since)
        found['replay_sha'] = hashlib.sha256((evidence / 'replay.json').read_bytes()).hexdigest()[:16] \
            if (evidence / 'replay.json').is_file() else None
        return found

    before, moved = counts(), {}

    def split(path: Path, target: Path, gone) -> None:
        lines = path.read_text().splitlines(keepends=True) if path.is_file() else []
        out = [line for line in lines if line.strip() and gone(json.loads(line))]
        if out:
            target.write_text(''.join(out))
            path.write_text(''.join(line for line in lines if line not in out))
        moved[path.name] = len(out)

    for name in ('events', 'messages', 'skips'):
        split(ms / f'antigravity-stop-{name}.jsonl', keep_ms / f'antigravity-stop-{name}.jsonl',
              lambda row: (row.get('conversationId') or row.get('session')) not in earlier
              and ((row.get('conversationId') or row.get('session')) in failed or row.get('at', 0) >= since))
    bound = [path.parent for path in ms.glob('finalize_*/session.yml')
             if (yaml.safe_load(path.read_text()) or {}).get('session') in failed]
    for directory in bound:
        shutil.move(str(directory), str(keep_ms / directory.name))
    moved['bindings'] = len(bound)
    split(evidence / 'agy' / 'starts.jsonl', keep_ev / 'agy' / 'starts.jsonl', lambda row: row.get('pid') in pids)
    for pid in pids:
        log = evidence / 'agy' / f'acp-{pid}.jsonl'
        if log.is_file():
            shutil.move(str(log), str(keep_ev / 'agy' / log.name))
    moved['acp_logs'] = len(pids)
    shutil.move(str(evidence / 'user2.since'), str(keep_ev / 'user2.since'))
    if (project / '.mcp.json').is_file():
        shutil.move(str(project / '.mcp.json'), str(project / '.mcp.json.claude-cross'))
        moved['mcp_json'] = 1
    print(json.dumps({'failed': sorted(failed), 'user1': sorted(earlier), 'checker_pids': sorted(pids),
                      'moved': moved, 'before': before, 'after': counts(),
                      'backups': [str(keep_ms), str(keep_ev)]}))
    return 0


if __name__ == '__main__':
    command = sys.argv[1]
    if command == 'child':
        sys.exit(child(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]))
    if command == 'negative':
        sys.exit(negative(Path(sys.argv[2]), Path(sys.argv[3])))
    if command == 'replay':
        sys.exit(replay(Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])))
    if command == 'reset-user2':
        sys.exit(reset_user2(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]))
    if command == 'paused':
        sys.exit(paused(Path(sys.argv[2]), Path(sys.argv[3]), float(sys.argv[4])))
    sys.exit(f'unknown command {command}')
