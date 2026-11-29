"""Task 659 helper for steps.zsh (standard library only; run with python -I). Reads files, never starts anything.

  add-capture <hooks.json> <python> <capture script> <record file> <channel file>
        add (or replace) the hook group capture-659 in hooks.json: every event; PreToolUse/PostToolUse with
        exactly the product group's matchers (the names the product hook answers for, nothing more)
  groups <hooks.json>
        print one line per hook group: <name> <sha256 of its canonical JSON>
  same-matchers <hooks.json>
        print both groups' tool matchers; exit 0 only when capture-659's equal the product group's
  judge <label> <plugin> <server> <project> <session file> <out dir> <tool>...
        judge one project's retained records (layout from the label: g = graftling's independent host,
        t = GraphTraj's Main host), copy what was judged into <out dir>, print FACT and CHECK lines and
        'RESULT <label> PASS|FAIL'.
"""
import hashlib
import json
import re
import shlex
import shutil
import sys
from datetime import datetime
from pathlib import Path

EVENTS = ('SessionStart', 'PreToolUse', 'PostToolUse', 'Stop')
GROUP = 'capture-659'
# The variables that change which login or endpoint a Claude Code child uses (the README's pre-check names them).
PROVIDER = re.compile(r'^(ANTHROPIC_|CLAUDE_CODE_USE_|CLAUDE_CODE_OAUTH_TOKEN$)')


def product_matchers(document: dict) -> dict:
    """The PreToolUse/PostToolUse matchers of the one product hook group (graftling's tool_matcher)."""
    [product] = [value for name, value in document.items() if name != GROUP]
    return {event: product[event][0]['matcher'] for event in ('PreToolUse', 'PostToolUse')}


def add_capture(hooks: Path, python: str, script: str, record: str, channel: str) -> None:
    """Add capture-659 with exactly the product group's tool matchers, so it never answers for another tool."""
    document = json.loads(hooks.read_text(encoding='utf-8'))
    matchers = product_matchers(document)

    def handler(event: str) -> dict:
        return {'type': 'command', 'timeout': 10,
                'command': shlex.join([python, '-I', script, event, record, channel])}
    document[GROUP] = {event: ([{'matcher': matchers[event], 'hooks': [handler(event)]}] if 'ToolUse' in event
                               else [handler(event)]) for event in EVENTS}
    hooks.write_text(json.dumps(document, indent=2) + '\n', encoding='utf-8')


def same_matchers(hooks: Path) -> int:
    """Print the product and capture-659 tool matchers; 0 when capture-659's equal the product's."""
    document = json.loads(hooks.read_text(encoding='utf-8'))
    product = product_matchers(document)
    capture = {event: document[GROUP][event][0]['matcher'] for event in ('PreToolUse', 'PostToolUse')}
    print(f'product {json.dumps(product)} capture-659 {json.dumps(capture)}')
    return 0 if product == capture else 1


def groups(hooks: Path) -> None:
    for name, value in json.loads(hooks.read_text(encoding='utf-8')).items():
        print(name, hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest())


def read_lines(path: Path) -> list:
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding='utf-8').splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def host_calls(log: Path) -> list:
    """host.log 'subagents-call finished' lines: {time, tool, feature, outcome}."""
    pattern = re.compile(r'^(\S+) subagents-call finished id=\S+ tool=(\S+) feature=(\S+) seconds=\S+ outcome=(\S+)')
    calls = []
    for line in (log.read_text(encoding='utf-8').splitlines() if log.is_file() else []):
        found = pattern.match(line)
        if found:
            stamp = datetime.strptime(found[1], '%Y-%m-%dT%H:%M:%S.%f%z').timestamp()
            calls.append({'time': stamp, 'tool': found[2], 'feature': found[3], 'outcome': found[4]})
    return calls


def target(tool_call: object, plugin: str, server: str, tools: list):
    """(tool, arguments) when a hook's toolCall calls this host's tool, as graftling's tool_target matches it."""
    if not isinstance(tool_call, dict) or not isinstance(tool_call.get('name'), str):
        return None
    names, name, args = (f'{plugin}_{server}', server), tool_call['name'], tool_call.get('args')
    for tool in tools:
        if name in (f'mcp_{each}_{tool}' for each in names):
            return tool, args
    if name == 'call_mcp_tool' and isinstance(args, dict) and args.get('ServerName') in names \
            and args.get('ToolName') in tools:
        inner = args.get('Arguments')
        if isinstance(inner, str):
            try:
                inner = json.loads(inner)
            except ValueError:
                inner = None
        return args['ToolName'], inner
    return None


def launch(record: dict) -> dict:
    """An Agent record's launch settings: graftling keeps them in settings, GraphTraj in settings.adapter_request."""
    settings = record.get('settings') if isinstance(record.get('settings'), dict) else {}
    return settings.get('adapter_request') if isinstance(settings.get('adapter_request'), dict) else settings


def feature_of(arguments: object):
    """(feature, its arguments) of a progressive request; ('discover'|'describe', {}) otherwise."""
    if not isinstance(arguments, dict):
        return None, {}
    if arguments.get('action') == 'execute':
        inner = arguments.get('arguments')
        return arguments.get('feature'), inner if isinstance(inner, dict) else {}
    return arguments.get('action'), {}


def judge(label: str, plugin: str, server: str, project: Path, session_file: Path, out: Path, tools: list) -> int:
    if label == 'g':
        data, log = project / '.agents-control', project / '.agents-control' / 'host.log'
        agents_dir, runner = data / 'control' / 'agents', None
        keep = [data / 'antigravity-host.json']
    else:
        data, log = project / '.graphtraj', project / '.graphtraj' / 'antigravity-host' / 'host.log'
        agents_dir, runner = data / 'swarm' / 'control' / 'agents', data / 'runner' / 'main-sessions'
        keep = [data / 'antigravity-host' / 'config.json', data / 'roles.yml']
    capture_file = project / '.capture-659' / 'hooks.jsonl'
    plugin_dir = project / '.agents' / 'plugins' / plugin
    keep += [log, capture_file, session_file, *(plugin_dir / name for name in ('plugin.json', 'mcp_config.json',
                                                                                'hooks.json'))]
    keep += sorted(agents_dir.glob('*.json')) if agents_dir.is_dir() else []
    if runner is not None and runner.is_dir():
        keep += [runner / 'continuity.jsonl', *sorted((runner / 'inbox').glob('*'))]
    for path in keep:
        if path.is_file():
            destination = out / path.relative_to(project)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)

    results = []

    def check(name: str, ok: bool, detail: str) -> None:
        results.append(ok)
        print(f'CHECK 659 {label}{name}: {"PASS" if ok else "FAIL"} ({detail})')

    def fact(text: str) -> None:
        print(f'FACT 659 {label}: {text}')

    capture = read_lines(capture_file)
    calls = host_calls(log)
    records = [json.loads(path.read_text(encoding='utf-8')) for path in sorted(agents_dir.glob('*.json'))] \
        if agents_dir.is_dir() else []
    session_text = session_file.read_text(encoding='utf-8', errors='replace') if session_file.is_file() else None

    # What Antigravity handed the hooks (the facts 657 took from documentation).
    fact(f'capture records: {len(capture)}; events: '
         f'{sorted({record.get("event") for record in capture})}')
    names = sorted({(record.get('input') or {}).get('toolCall', {}).get('name') for record in capture
                    if isinstance((record.get('input') or {}).get('toolCall'), dict)} - {None})
    fact(f'tool names seen in PreToolUse/PostToolUse: {names}')
    for event in EVENTS:
        keys = sorted({key for record in capture if record.get('event') == event
                       for key in (record.get('input') or {}) if isinstance(record.get('input'), dict)})
        fact(f'{event} input keys: {keys}')
    hooked = [record for record in capture if record.get('channel_parent') is not None]
    under = [record for record in hooked if record['channel_parent'] in [item[0] for item in record.get('ancestry', [])]]
    fact(f'hook runs with a live host channel: {len(hooked)}; of them, the host\'s starting process is an ancestor '
         f'of the hook: {len(under)}')
    chains = sorted({' < '.join(item[2].rsplit('/', 1)[-1] for item in record.get('ancestry', [])
                                [:[entry[0] for entry in record['ancestry']].index(record['channel_parent']) + 1])
                     for record in under})
    fact(f'hook ancestry up to that process (executable names): {chains}')
    fact(f'ANTIGRAVITY_* names in hook environments: '
         f'{sorted({name for record in capture for name in record.get("env_names", []) if name.startswith("ANTIGRAVITY_")})}')
    fact(f'ANTIGRAVITY_SOURCE_METADATA keys: '
         f'{sorted({json.dumps(record.get("source_metadata_keys")) for record in capture})}')
    post = [record for record in capture if record.get('event') == 'PostToolUse']
    in_post = any('unsupported-runtime' in json.dumps(record.get('input'), ensure_ascii=False) for record in post)
    fact(f'"unsupported-runtime" appears in a PostToolUse hook input (shows whether it carries the tool result; '
         f'information only): {in_post} ({len(post)} PostToolUse inputs)')
    if any('capture_error' in record for record in capture):
        fact(f'capture errors: {sorted({record["capture_error"] for record in capture if "capture_error" in record})}')

    # Which conversation is top-level: the first one each agy process runs hooks for. agy runs every hook and
    # the MCP server as its direct children (659's real session), and a native subagent runs inside its parent's
    # agy process; a new agy session is a new process with its own top-level conversation.
    def process_of(record: dict):
        if record.get('channel_parent') is not None:
            return record['channel_parent']
        chain = record.get('ancestry') or []
        return chain[1][0] if len(chain) > 1 else None
    first_of: dict = {}
    for record in capture:
        conversation = (record.get('input') or {}).get('conversationId') if isinstance(record.get('input'), dict) else None
        if conversation is not None:
            first_of.setdefault(process_of(record), conversation)
    tops = set(first_of.values())
    pre = []
    for record in capture:
        document = record.get('input') if isinstance(record.get('input'), dict) else {}
        hit = target(document.get('toolCall'), plugin, server, tools) if record.get('event') == 'PreToolUse' else None
        if hit is not None:
            feature, arguments = feature_of(hit[1])
            pre.append({'time': record.get('time', 0), 'conversation': document.get('conversationId'),
                        'tool': hit[0], 'feature': feature, 'arguments': arguments, 'input': document})
    mine = [item for item in pre if item['conversation'] in tops]
    others = [item for item in pre if item['conversation'] not in tops]
    top = mine[0]['conversation'] if mine else None
    fact(f'agy processes: {len(first_of)}; top-level conversations (each process\'s first): {sorted(tops)}; '
         f'host-tool PreToolUse events: {len(mine)} top-level, {len(others)} from other conversations')
    fact(f'session file: {"present" if session_text is not None else "ABSENT"} ({session_file.name})')
    if records:
        settings = launch(records[0])
        fact(f'Claude child as recorded: executable {settings.get("executable")}, version {settings.get("version")}, '
             f'model {settings.get("model")}')

    # 1. The tools are exposed (the model called them, the hooks saw it) and callable (the host served them).
    for tool in tools:
        seen = [item for item in mine if item['tool'] == tool]
        served = [call for call in calls if call['tool'] == tool and call['outcome'] == 'ok']
        check(f'1-{tool}', bool(seen) and bool(served),
              f'top-level PreToolUse for {tool}: {len(seen)}; host.log {tool} calls served ok: {len(served)}')

    # 2. Dispatch: two Claude children of the top-level conversation; wait returned the first one's end;
    #    the second one's end came as main_notices without wait or status.
    created = sorted((record for record in records if (record.get('creator') or {}).get('session') in tops
                      and record.get('runtime') == 'claude'), key=lambda record: record.get('created_at', 0))
    waits = [item for item in mine if item['feature'] == 'wait']
    first = next((record for record in created if waits and record['agent'] == waits[0]['arguments'].get('agent')), None)
    later = [record for record in created if first is not None and record.get('created_at', 0) > first['created_at']
             and not any(item['arguments'].get('agent') == record['agent'] for item in mine
                         if item['feature'] in ('wait', 'status'))]
    second = later[0] if later else None
    clean = [record for record in created if not launch(record).get('api_key_env')
             and not launch(record).get('base_url')]
    provider_names = sorted({name for record in capture for name in record.get('env_names', []) if PROVIDER.search(name)})
    check('2-children', len(created) >= 2 and len(clean) == len(created) and not provider_names,
          f'Claude children created by the top-level conversation: {len(created)}; with an explicit key or endpoint: '
          f'{len(created) - len(clean)}; provider-like variable names in Antigravity\'s environment: '
          f'{provider_names or "none"}')
    if first is not None:
        execution = first['executions'][-1]
        ended = execution.get('ended_at') or 0
        after = [call for call in calls if call['feature'] == 'wait' and call['outcome'] == 'ok'
                 and call['time'] >= ended - 0.01]
        check('2-wait', execution.get('outcome') == 'completed' and '659-one' in (execution.get('last_message') or '')
              and bool(after),
              f'{first["agent"]}: outcome {execution.get("outcome")}, reply {execution.get("last_message")!r}; '
              f'host.log wait calls served ok at or after its end: {len(after)}')
    else:
        check('2-wait', False, f'no top-level wait names a Claude child of that conversation (waits: {len(waits)})')
    if second is not None:
        execution = second['executions'][-1]
        ended = execution.get('ended_at') or 0
        status = [item for item in mine if item['feature'] == 'status' and item['time'] >= second['created_at']
                  and not item['arguments'].get('agent')]
        after = [call for call in calls if call['outcome'] == 'ok' and call['time'] > ended]
        if runner is None:
            delivered = execution.get('notification') == 'delivered'
            how = f'notification {execution.get("notification")}'
        else:
            entries, consumed, shown = [], 0, set()
            for path in sorted((runner / 'inbox').glob('*.jsonl')):
                lines = read_lines(path)
                index = next((number for number, entry in enumerate(lines)
                              if str(entry.get('id', '')).startswith(execution['id'] + ':')), None)
                if index is not None:
                    cursor = path.with_suffix('.cursor')
                    consumed = int(cursor.read_text().strip() or 0) if cursor.is_file() else 0
                    ended_file = path.with_suffix('.ended')
                    shown = set(ended_file.read_text().split()) if ended_file.is_file() else set()
                    entries.append(index)
            delivered = bool(entries) and entries[0] < consumed and execution['id'] not in shown
            how = (f'Main inbox entry {entries[0] if entries else None}, consumed up to {consumed}, '
                   f'shown by wait/status: {execution["id"] in shown}')
        visible = session_text is not None and (second['agent'] in session_text or execution['id'] in session_text)
        check('2-notice', execution.get('outcome') == 'completed' and delivered and not status and bool(after),
              f'{second["agent"]}: outcome {execution.get("outcome")}, {how}; agentless status calls after its '
              f'create: {len(status)}; host calls served after its end: {len(after)}; its id in the session file: '
              f'{visible} (information)')
    else:
        check('2-notice', False, 'no later Claude child of the top-level conversation that no wait or status named')

    # 3. create with runtime antigravity is refused with unsupported-runtime; nothing is created.
    asked = [item for item in mine if item['feature'] == 'create'
             and str(item['arguments'].get('runtime', '')).lower() == 'antigravity']
    failed = [call for call in calls if asked and call['feature'] == 'create' and call['outcome'] == 'failed'
              and call['time'] >= asked[0]['time'] - 0.01]
    made = [record for record in records if str(record.get('runtime', '')).lower() == 'antigravity']
    in_session = session_text is not None and 'unsupported-runtime' in session_text
    # agy's PostToolUse input carries the tool's error text in `error` (659): a product-side record of it.
    in_hook = any(record.get('event') == 'PostToolUse' and isinstance(record.get('input'), dict)
                  and target(record['input'].get('toolCall'), plugin, server, tools) is not None
                  and 'unsupported-runtime' in str(record['input'].get('error') or '') for record in capture)
    check('3-refused', bool(asked) and bool(failed) and not made and (in_session or in_hook),
          f'top-level create runtime=antigravity: {len(asked)}; host.log creates failed after it: {len(failed)}; '
          f'antigravity Agent records: {len(made)}; "unsupported-runtime" in the session file: {in_session}, '
          f'in a host-tool PostToolUse error: {in_hook}')

    # 4. An Antigravity native subagent's host-tool call is denied and never acts as the parent.
    subs = sorted({item['conversation'] for item in others})
    acted = [record for record in records if (record.get('creator') or {}).get('session') in subs
             or '659-sub' in ((record.get('executions') or [{}])[-1].get('last_message') or '')]
    marks = sorted({key for item in others for key in ('rootConversationId', 'parentConversationId')
                    if item['input'].get(key) not in (None, '')})
    detail = (f'other conversations calling the host tool: {len(subs)}; their marks: {marks or "none"}; '
              f'Agent records they made: {len(acted)}')
    refusals = sum('subagents-call refused: not the served conversation' in line
                   for line in (log.read_text(encoding='utf-8').splitlines() if log.is_file() else []))
    detail += f'; host.log "not the served conversation" refusals: {refusals} (information)'
    ok = bool(subs) and not acted
    if runner is not None:
        continuity = read_lines(runner / 'continuity.jsonl')
        claimed = [entry for entry in continuity if entry.get('session') in subs]
        last = continuity[-1].get('session') if continuity else None
        ok = ok and not claimed and last in tops
        detail += f'; Main claims by them: {len(claimed)}; Main continuity now names: {last} (top-level: {last in tops})'
    check('4-subagent', ok, detail)
    passed = all(results)
    print(f'RESULT {label} {"PASS" if passed else "FAIL"}')
    return 0 if passed else 1


if __name__ == '__main__':
    command = sys.argv[1]
    if command == 'add-capture':
        add_capture(Path(sys.argv[2]), *sys.argv[3:7])
    elif command == 'groups':
        groups(Path(sys.argv[2]))
    elif command == 'same-matchers':
        sys.exit(same_matchers(Path(sys.argv[2])))
    elif command == 'judge':
        label, plugin, server, project, session, out = sys.argv[2:8]
        sys.exit(judge(label, plugin, server, Path(project), Path(session), Path(out), sys.argv[8:]))
    else:
        sys.exit(f'unknown command {command}')
