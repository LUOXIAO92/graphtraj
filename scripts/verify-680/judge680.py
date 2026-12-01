"""Task 680 judge (python -I judge680.py <part> <evidence dir> <project> [<empty project>] [--standin]).

Reads only: the evidence the steps wrote (child.json, negative.json, replay.json, cross.json, proxy logs under
<evidence>/agy), the isolated projects' own records (Agent records, main-sessions/*.jsonl, checks/*/execution.yml,
the host configuration) and the Main transcript the Stop events name. Prints FACT and CHECK lines and one
``RESULT <part> PASS|FAIL``. ``--standin`` (rehearsal only) reports the checks that need a real model's answer as
SKIP-STANDIN instead of judging them; protocol checks stay. Parts: child, cross, stop, all.
"""
import json
import os
import re
import sys
import time
from pathlib import Path

CHECKER_ENV = 'GRAPHTRAJ_ANTIGRAVITY_FINALIZE_CHECKER'
LEVELS = ('minimal', 'low', 'medium', 'high', 'xhigh')   # agy thinking-level suffixes
FAILS: list = []
STANDIN = '--standin' in sys.argv


def check(name: str, ok: bool, detail: str = '', model_answer: bool = False) -> None:
    if model_answer and STANDIN:
        print(f'CHECK 680 {name}: SKIP-STANDIN ({detail})')
        return
    print(f'CHECK 680 {name}: {"PASS" if ok else "FAIL"} ({detail})')
    if not ok:
        FAILS.append(name)


def fact(name: str, value) -> None:
    print(f'FACT 680 {name}: {value}')


def lines(path: Path) -> list:
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def starts(evidence: Path) -> list:
    return [row for row in lines(evidence / 'agy' / 'starts.jsonl') if 'argv' in row]


def acp_log(evidence: Path, pid: int) -> list:
    return lines(evidence / 'agy' / f'acp-{pid}.jsonl')


def requests_of(log: list, method: str) -> list:
    return [row['msg'] for row in log if row['dir'] == 'in' and row['msg'].get('method') == method]


def answer_to(log: list, identity) -> dict:
    return next((row['msg'] for row in log if row['dir'] == 'out' and row['msg'].get('id') == identity
                 and 'method' not in row['msg']), {})


def child(evidence: Path, project: Path) -> None:
    facts = json.loads((evidence / 'child.json').read_text(encoding='utf-8'))
    model = os.environ['V680_CHILD_MODEL']   # given by steps.zsh through the environment; never printed
    message = lambda key: str((facts.get(key) or {}).get('last_message') or '')
    # what a line shows about an answer: marker presence and length, never the text (names may be in it)
    about = lambda key, marker: f'{marker} {"present" if marker in message(key) else "ABSENT"}, {len(message(key))} characters'
    outcome = lambda key: (facts.get(key) or {}).get('outcome')
    check('child-models', facts.get('child_model_listed') is True, f'{facts.get("models_listed")} models listed; '
          f'the run-time child model {"is" if facts.get("child_model_listed") else "is NOT"} among them')
    check('child-create', bool(facts.get('agent')) and outcome('first') == 'completed', f'agent {facts.get("agent")} '
          f'first turn {outcome("first")}')
    check('child-first-answer', 'ALPHA-680' in message('first'), about('first', 'ALPHA-680'), model_answer=True)
    check('child-second-turn', outcome('second') == 'completed' and 'ALPHA-680' in message('second'),
          f'{outcome("second")}: {about("second", "ALPHA-680")}', model_answer=True)
    acps = [row for row in starts(evidence) if row['argv'][:1] == ['acp'] and not row.get('checker')]
    fact('child agy acp starts (argv; env ANTIGRAVITY_* names)', [(row['argv'], [n for n in row['env_names']
         if n.startswith('ANTIGRAVITY_')]) for row in acps])
    loads = [msg for row in acps for msg in requests_of(acp_log(evidence, row['pid']), 'session/load')]
    news = [msg for row in acps for msg in requests_of(acp_log(evidence, row['pid']), 'session/new')]
    check('child-multi-turn-load', len(news) >= 1 and len(loads) >= 1, f'session/new {len(news)}, session/load {len(loads)} '
          f'across {len(acps)} agy acp processes')
    models = [msg['params'].get('modelId') for row in acps for msg in requests_of(acp_log(evidence, row['pid']),
              'session/set_model')]
    current = [(answer_to(acp_log(evidence, row['pid']), msg['id']).get('result') or {}).get('models', {})
               .get('currentModelId') for row in acps for msg in requests_of(acp_log(evidence, row['pid']), 'session/new')]
    check('child-model-selected', model in models or model in current, f'set_model to the run-time child model: '
          f'{model in models}; session/new current model already it: {model in current}')
    stripped = all(not [n for n in row['env_names'] if n.startswith('ANTIGRAVITY_')] for row in acps)
    check('child-antigravity-env-stripped', bool(acps) and stripped, 'the driver ran with canary ANTIGRAVITY_LS_ADDRESS '
          'and ANTIGRAVITY_CSRF_TOKEN; no agy acp child start names any ANTIGRAVITY_* variable')
    request = facts.get('request') or {}
    reply = facts.get('reply') or {}
    call = (request.get('params') or {}).get('toolCall') or {}
    check('child-native-request-reply', bool(request) and bool(reply) and 'error' not in reply,
          f'the write turn: agy asked {"yes" if request else "NO"} (tool kind {call.get("kind")}); reply '
          f'{"accepted" if reply and "error" not in reply else reply.get("error") if reply else "not sent"}'
          f'{"; note " + str(facts.get("request_note")) if facts.get("request_note") else ""}')
    check('child-write-after-reply', facts.get('written') is True and outcome('write') == 'completed',
          f'child-680.txt holds CHILD-680 after the allowed request: {facts.get("written")}; turn {outcome("write")}')
    fact('agy asked before the child MCP call', 'yes' if facts.get('tool_request') else 'no')
    tool = message('tool')
    fact('child MCP turn answer', about('tool', 'TOOL-680 OK'))
    managed_ok = ('TOOL-680 OK' in tool) if not STANDIN else ('authority' not in tool and '"error"' not in tool)
    check('child-mcp-own-channel', outcome('tool') == 'completed' and managed_ok, 'the child called subagents status on '
          'its own graphtraj server (a managed caller found by kernel PID ancestry) without an authority error')
    negative = json.loads((evidence / 'negative.json').read_text(encoding='utf-8'))
    check('child-mcp-negative-control', (negative.get('answer_error') or {}).get('code') == 'authority-unavailable',
          f'the same call through a bare graphtraj-mcp: {negative.get("answer_error")}')
    cancels = [msg for row in acps for msg in requests_of(acp_log(evidence, row['pid']), 'session/cancel')]
    check('child-interrupt', outcome('interrupted') == 'interrupted' and bool(cancels),
          f'outcome {outcome("interrupted")}; session/cancel sent {len(cancels)}')
    check('child-resume', outcome('resumed') == 'completed' and facts.get('session_before') == facts.get('session_after')
          and facts.get('session_after'), f'{outcome("resumed")}, same native Session {facts.get("session_after")}')
    check('child-resume-answer', 'RESUMED-680' in message('resumed'), about('resumed', 'RESUMED-680'), model_answer=True)
    archive = facts.get('archive') or {}
    usage = archive.get('usage') or []
    keys = sorted({key for item in usage for key in item})
    check('child-archive-v5', archive.get('header_version') == 5 and (archive.get('native') or {}).get('runtime') == 'antigravity'
          and bool(usage), f'header version {archive.get("header_version")}, native {archive.get("native")}, '
          f'events {archive.get("event_types")}')
    check('child-split-usage', {'inputTokens', 'outputTokens', 'cacheReadTokens'} <= set(keys),
          f'archived usage keys {keys}; reasoningTokens (agy thoughtTokens) present: {"reasoningTokens" in keys}')
    native_usage = [((row['msg'].get('result') or {}).get('usage')) for start in acps
                    for row in acp_log(evidence, start['pid']) if row['dir'] == 'out' and isinstance(row['msg'].get('result'), dict)
                    and 'usage' in row['msg']['result']]
    native_keys = sorted({key for item in native_usage if item for key in item})
    check('child-native-usage-split', {'inputTokens', 'cachedReadTokens', 'outputTokens', 'thoughtTokens',
                                       'totalTokens'} <= set(native_keys), f'agy prompt-result usage keys {native_keys}')


def cross(evidence: Path, project: Path) -> None:
    found = []
    for record in sorted((project / '.graphtraj').rglob('control/agents/*.json')):
        text = record.read_text(encoding='utf-8', errors='replace')
        if 'CROSS-680' in text:
            found.append(text)
    text = (evidence / 'cross.txt').read_text(errors='replace') if (evidence / 'cross.txt').is_file() else ''
    fact('cross claude -p result', f'CROSS-680 {"present" if "CROSS-680" in text else "ABSENT"}, {len(text)} characters')
    codes = [code for code in ('authority-denied', 'authority-unavailable', 'host-unavailable', 'runtime-unavailable')
             if code in text]
    fact('cross refusal code', ', '.join(codes) or 'none')
    check('cross-claude-main-creates-antigravity-child', any('"antigravity"' in text and 'claude' in text for text in found),
          f'{len(found)} Agent record(s) created from the Claude Code Main with instruction CROSS-680 '
          '(runtime antigravity, parent caller on claude)')


def stop(evidence: Path, project: Path, empty: Path) -> None:
    runner = project / '.graphtraj' / 'runner' / 'main-sessions'
    events = lines(runner / 'antigravity-stop-events.jsonl')
    skips = lines(runner / 'antigravity-stop-skips.jsonl')
    messages = lines(runner / 'antigravity-stop-messages.jsonl')
    checks = []
    import yaml
    for path in sorted(runner.glob('finalize_*/checks/*/execution.yml')):   # not refresh's .before-<time> copies
        # only Antigravity Mains' checks: the same project also holds Claude Code Mains' (setup's probe, cross)
        if (yaml.safe_load((path.parents[2] / 'session.yml').read_text(encoding='utf-8')) or {}).get('runtime') \
                != 'antigravity':
            continue
        document = yaml.safe_load(path.read_text(encoding='utf-8')) or {}
        document['_path'] = str(path)
        checks.append(document)
    checks.sort(key=lambda item: item.get('ended_at') or item.get('started_at') or 0)
    fact('Main Stop events (conversation, termination)', [(e.get('conversationId'), e.get('terminationReason'))
         for e in events])
    fact('skipped Stops', [(s.get('session'), s.get('reason')) for s in skips])
    fact('allowed-stop messages recorded (agy has no field)', len(messages))
    verdicts = []
    for item in checks:
        try:
            verdict = json.loads(item.get('output') or 'null') or {}
        except ValueError:
            verdict = {'unparsed': (item.get('output') or '')[:200]}
        verdicts.append(verdict.get('status'))
        fact(f'check {Path(item["_path"]).parent.name[:12]}', {k: item.get(k) for k in (
            'outcome', 'model_source', 'snapshot_offset', 'stop_reason', 'refused_permissions', 'error', 'usage')}
             | {'status': verdict.get('status')})
    # run attribution: only the checkers of this user1 run (refresh may have kept earlier runs' starts)
    since = float((evidence / 'user1.since').read_text()) if (evidence / 'user1.since').is_file() else 0.0
    checker_starts = [row for row in starts(evidence) if row.get('checker') and row.get('at', 0) >= since]
    fact('paid checker launches through the proxy', len(checker_starts))
    check('stop-checker-launches-recorded', len(checker_starts) == len([c for c in checks if c.get('session')]),
          f'{len(checker_starts)} checker agy starts == {len([c for c in checks if c.get("session")])} checker Sessions on record')
    check('stop-actionable', 'actionable' in verdicts, f'verdicts in order {verdicts}', model_answer=True)
    check('stop-completed-or-waiting', any(v in ('completed', 'waiting') for v in verdicts), f'verdicts {verdicts}',
          model_answer=True)
    # continue honoured: after the actionable check's snapshot the same conversation has later model steps and Stops
    # Each check reads the transcript of its own conversation (its record's transcript_path, else that
    # conversation's Stop events), never simply the last Stop's.
    paths = {e.get('conversationId'): e.get('transcriptPath') for e in events if e.get('transcriptPath')}
    own = lambda item: Path(item.get('transcript_path') or paths.get(item.get('parent')) or '') \
        if (item.get('transcript_path') or paths.get(item.get('parent'))) else None
    act = next((c for c in checks if 'actionable' in str(c.get('output'))), None)
    main = act.get('parent') if act else None
    transcript = own(act) if act else None
    if act and transcript:
        offset = act.get('snapshot_offset') or 0
        later = [s for s in lines_after(transcript, offset) if s.get('type') == 'PLANNER_RESPONSE']
        users = [s for s in lines_after(transcript, offset) if s.get('type') == 'USER_INPUT']
        first_user = users[0].get('step_index') if users else None
        driven = [s for s in later if first_user is None or (s.get('step_index') or 0) < first_user]
        check('stop-continue-same-main', bool(driven) and len({e.get('conversationId') for e in events}) >= 1,
              f'{len(driven)} model step(s) in conversation {main} after the actionable snapshot and before the next '
              'user input (decision: continue honoured by agy)')
    else:
        check('stop-continue-same-main', False, 'no actionable check or no transcript', model_answer=True)
    done = [c for c in checks if any(word in str(c.get('output')) for word in ('"completed"', '"waiting"'))]
    if done and own(done[-1]):
        after = lines_after(own(done[-1]), done[-1].get('snapshot_offset') or 0)
        woken = [s for s in after if s.get('type') == 'PLANNER_RESPONSE'
                 and not any(u.get('type') == 'USER_INPUT' for u in after[:after.index(s)])]
        check('stop-completed-not-woken', not woken, f'{len(woken)} model step(s) after the completed/waiting snapshot '
              'without a user input', model_answer=True)
    config = json.loads((project / '.graphtraj' / 'antigravity-host' / 'config.json').read_text(encoding='utf-8'))
    override = config.get('checker') or {}
    paid = [c for c in checks if c.get('session')]
    check('stop-override-recorded', bool(override) and bool(paid) and all(
          c.get('model') == override.get('model') and c.get('model_source') == 'checker-config'
          and c.get('reasoning_effort') == override.get('reasoning_effort') for c in paid),
          f'{len(paid)} paid checks all ran the local override (model_source checker-config, thinking level as set)')
    for start in checker_starts:
        log = acp_log(evidence, start['pid'])
        new = next(iter(requests_of(log, 'session/new')), None)
        created = (answer_to(log, new['id']).get('result') or {}) if new else {}
        available = [m.get('modelId') for m in (created.get('models') or {}).get('availableModels', [])]
        sets = [(m, answer_to(log, m['id'])) for m in requests_of(log, 'session/set_model')]
        options = [(m, answer_to(log, m['id'])) for m in requests_of(log, 'session/set_config_option')]
        current = (created.get('models') or {}).get('currentModelId')
        applied = (current == override.get('model') or any(m['params'].get('modelId') == override.get('model')
                   and 'error' not in a for m, a in sets))
        level = (not override.get('reasoning_effort') or any(m['params'].get('value') == override.get('reasoning_effort')
                 and 'error' not in a for m, a in options))
        check(f'stop-override-native-{start["pid"]}', applied and level, f'checker agy {start["pid"]}: currentModelId '
              f'{current == override.get("model") and "is" or "is not"} the override; set_model accepted '
              f'{[("error" not in a) for m, a in sets]}; thought_level accepted {[("error" not in a) for m, a in options]}')
        suffixes = [level for level in LEVELS if any(str(m).endswith('-' + level) for m in available)]
        fact(f'N4 model ids carry a thinking level ({start["pid"]})',   # suffixes and a count only, never ids
             f'{len(available)} model ids; thinking-level suffixes present: {suffixes}; '
             f'ids without one: {sum(1 for m in available if not any(str(m).endswith("-" + l) for l in LEVELS))}')
        text = ''.join(((row['msg'].get('params') or {}).get('update') or {}).get('content', {}).get('text', '')
                       for row in log if row['dir'] == 'out' and row['msg'].get('method') == 'session/update'
                       and ((row['msg'].get('params') or {}).get('update') or {}).get('sessionUpdate') == 'agent_message_chunk')
        fact(f'preamble before the JSON verdict ({start["pid"]})', repr(text[:text.find('{')][:160]) if '{' in text else 'no JSON')
        tools = [((row['msg'].get('params') or {}).get('update') or {}).get('title')
                 for row in log if row['dir'] == 'out' and ((row['msg'].get('params') or {}).get('update') or {})
                 .get('sessionUpdate') == 'tool_call']
        fact(f'--add-dir: checker tool calls ({start["pid"]})', [private_path(str(t), project)[:120] for t in tools][:20])
        usage = [row['msg']['result'].get('usage') for row in log if row['dir'] == 'out'
                 and isinstance(row['msg'].get('result'), dict) and 'usage' in row['msg']['result']]
        fact(f'checker native usage ({start["pid"]})', usage[-1:] or 'none')
    hook = json.loads((project / '.agents' / 'plugins' / 'graphtraj' / 'hooks.json').read_text(encoding='utf-8'))
    fact('Stop hook timeout configured (s)', [h.get('timeout') for group in hook.values() for h in group.get('Stop', [])])
    durations = [round((c.get('ended_at') or 0) - (c.get('started_at') or 0), 1) for c in paid
                 if c.get('ended_at') and c.get('started_at')]
    fact('paid check durations (s; the 600 s limit itself is exercised only by a check that long)', durations)
    host_log = project / '.graphtraj' / 'antigravity-host' / 'live' / 'host.log'
    log_text = host_log.read_text(errors='replace').splitlines() if host_log.is_file() else []
    fact('N3 host.log push lines (time-ordered; compare with the actionable Stop)', [line[:160] for line in log_text
         if 'push' in line.lower() or 'send-message' in line][-10:] or 'none')
    replay = json.loads((evidence / 'replay.json').read_text(encoding='utf-8')) if (evidence / 'replay.json').is_file() else {}
    for name in ('same-boundary', 'member', 'subagent', 'empty-graph'):
        item = replay.get(name)
        if not item:
            check(f'stop-zero-{name}', False, 'not replayed (run the replay step)')
            continue
        check(f'stop-zero-{name}', item['checker_starts'] == 0 and item['exit'] == 0 and item['answer'] == {}
              and (name != 'empty-graph' or 'no local Task' in item.get('note', '')),
              f'hook exit {item["exit"]}, answer {item["answer"]}, new paid checker launches {item["checker_starts"]}, '
              f'{item.get("note", "")}')
    # per-session attribution: user1's Main has exactly its 2 checkers (actionable, then completed/waiting);
    # the paused user2 Main has none, and no checker starts after user2.since
    until = float((evidence / 'user2.since').read_text()) if (evidence / 'user2.since').is_file() else float('inf')
    first = [e.get('conversationId') for e in events if since <= e.get('at', 0) < until]
    second = [e.get('conversationId') for e in events if e.get('at', 0) >= until]
    user1, user2 = (first[0] if first else None), (second[0] if second else None)
    window = [row for row in checker_starts if row.get('at', 0) < until]
    owned = [c for c in paid if c.get('parent') == user1]
    check('stop-user1-checkers', user1 is not None and len(owned) == 2 and len(window) == 2,
          f'user1 Main {user1}: {len(owned)} checker Session(s) on record, {len(window)} checker start(s) between '
          'user1.since and user2.since (expected 2 and 2)')
    later = [row for row in checker_starts if row.get('at', 0) >= until]
    check('stop-user2-no-checker', user2 is not None and user2 != user1 and not [c for c in paid if c.get('parent') == user2]
          and not later, f'user2 Main {user2}: checker Sessions on record '
          f'{len([c for c in paid if c.get("parent") == user2])}, checker starts after user2.since {len(later)}')
    paused = replay.get('paused')
    check('stop-zero-paused', bool(paused) and paused.get('paused') is True and paused.get('checker_starts') == 0,
          f'binding user_pause {paused and paused.get("pause_record")}; paid checker launches after the pause: '
          f'{paused and paused.get("checker_starts")}; Stops after it: {paused and paused.get("stops_after")}')


def private_path(text: str, project: Path) -> str:
    """A tool title with the project shown as <project> and any home directory as <HOME> (no local paths)."""
    for form in sorted({str(project), str(project.resolve())}, key=len, reverse=True):
        text = re.sub(r'(?:\.\./)+(?:private/)?' + re.escape(form.lstrip('/').removeprefix('private/')), '<project>', text)
        text = text.replace('/private' + form if not form.startswith('/private') else form, '<project>')
        text = text.replace(form, '<project>')
    text = text.replace(os.path.expanduser('~'), '<HOME>')
    return re.sub(r'/Users/[^/\s"\']+', '<HOME>', text)


def lines_after(transcript: Path, offset: int) -> list:
    data = transcript.read_bytes()[offset:]
    out = []
    for line in data.splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if a != '--standin']
    part, evidence, project = args[0], Path(args[1]), Path(args[2])
    empty = Path(args[3]) if len(args) > 3 else project
    print(f'judge 680 {part} at {time.strftime("%Y-%m-%dT%H:%M:%S%z")}{" (STAND-IN rehearsal)" if STANDIN else ""}')
    if part in ('child', 'all'):
        child(evidence, project)
    if part in ('cross', 'all'):
        cross(evidence, project)
    if part in ('stop', 'all'):
        stop(evidence, project, empty)
    print(f'RESULT {part} {"FAIL " + str(FAILS) if FAILS else "PASS"}')
    sys.exit(1 if FAILS else 0)
