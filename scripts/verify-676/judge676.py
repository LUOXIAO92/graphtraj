"""Task 676 helper for steps.zsh (run with the candidate venv's python -I). Reads files, never starts agy or agentapi.

  add-capture <hooks.json> <python> <capture script> <record file> <channel file> <server module>
        add (or replace) the hook group capture-676 BESIDE the product's group: SessionStart, PreInvocation, Stop;
        PreToolUse/PostToolUse with exactly the product group's matcher; one more PostToolUse entry for run_command
        (PostToolUse cannot change a decision). The product's group is not touched.
  groups <hooks.json>          one line per hook group: <name> <sha256 of its canonical JSON>
  same-matchers <hooks.json>   exit 0 only when capture-676's host-tool matchers equal the product group's
  sidecar-seed <gemini dir>    an unrelated config.json key and Sidecar the product must keep
  sidecar-written <gemini dir> <id> <project> <host module>   the managed Sidecar's files after configuration --write
  sidecar-removed <gemini dir> <id> <uninstall output file>   only that Sidecar gone after uninstall
  judge g <project> <out dir>                  criterion A (graftling's independent host)
  judge t <project> <out dir> <task graph json> <setup facts> <672 judge file>   criteria B and C (GraphTraj)
Each judge copies what it read into <out dir>, prints FACT and CHECK lines and 'RESULT <label> PASS|FAIL'.

Turns are told apart by the step tag every user prompt of README starts with ("[676-A2]", "[676-B3]", ...): a hook
input's lastUserInput names the step the user typed; a turn Antigravity starts by itself (agentapi send-message)
comes between one step's Stop and the next step's first hook. A marker "appeared in a turn" when capture-676's
count of it in the transcript rose within that window (capture676.py MARKERS), so a prompt that names the marker
(it is in the transcript before the turn) never counts as the model's answer.
"""
import hashlib
import json
import re
import shlex
import shutil
import sys
from datetime import datetime
from pathlib import Path

GROUP = 'capture-676'
TOOL_EVENTS = ('PreToolUse', 'PostToolUse')
PLAIN_EVENTS = ('SessionStart', 'PreInvocation', 'Stop')
RUN_COMMAND = 'run_command'
END_EVENTS = {'completed', 'failed', 'interrupted', 'timed_out'}
SLACK = 1.0          # host.log lines carry whole seconds
TAG = re.compile(r'\[676-([AB])(\d+)\]')
SIDECAR_FIELDS = {'command', 'args', 'restart_policy', 'description'}
OTHER = 'other-676'


# ---------------------------------------------------------------- hooks.json

def product_group(document: dict) -> dict:
    [product] = [value for name, value in document.items() if name != GROUP]
    return product


def add_capture(hooks: Path, python: str, script: str, record: str, channel: str, module: str) -> None:
    document = json.loads(hooks.read_text(encoding='utf-8'))
    product = product_group(document)

    def handler(event: str) -> dict:
        return {'type': 'command', 'timeout': 10,
                'command': shlex.join([python, '-I', script, event, record, channel, module])}
    group = {event: [handler(event)] for event in PLAIN_EVENTS}
    for event in TOOL_EVENTS:
        group[event] = [{'matcher': product[event][0]['matcher'], 'hooks': [handler(event)]}]
    group['PostToolUse'].append({'matcher': RUN_COMMAND, 'hooks': [handler('PostToolUse')]})
    document[GROUP] = group
    hooks.write_text(json.dumps(document, indent=2) + '\n', encoding='utf-8')


def same_matchers(hooks: Path) -> int:
    document = json.loads(hooks.read_text(encoding='utf-8'))
    product = {event: product_group(document)[event][0]['matcher'] for event in TOOL_EVENTS}
    capture = {event: document[GROUP][event][0]['matcher'] for event in TOOL_EVENTS}
    events = sorted(product_group(document))
    print(f'product events {events}; product {json.dumps(product)} capture-676 {json.dumps(capture)} + PostToolUse '
          f'{document[GROUP]["PostToolUse"][1]["matcher"]}')
    return 0 if product == capture and {'SessionStart', 'PreInvocation'} <= set(events) else 1


def groups(hooks: Path) -> None:
    for name, value in json.loads(hooks.read_text(encoding='utf-8')).items():
        print(name, hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest())


# ---------------------------------------------------------------- the managed Sidecar (scratch gemini dir)

def sidecar_seed(gemini: Path) -> int:
    (gemini / 'sidecars' / OTHER).mkdir(parents=True, exist_ok=True)
    (gemini / 'sidecars' / OTHER / 'sidecar.json').write_text(json.dumps({'command': '/bin/true', 'args': []}) + '\n')
    (gemini / 'config.json').write_text(json.dumps({'unrelated676': {'keep': [1, 2]},
                                                    'sidecars': {OTHER: {'enabled': False}}}, indent=2) + '\n')
    print(f'seeded {gemini}: config.json unrelated676 + sidecars.{OTHER}; sidecars/{OTHER}/sidecar.json')
    return 0


def sidecar_written(gemini: Path, identifier: str, project: str, module: str) -> int:
    problems = []
    path = gemini / 'sidecars' / identifier / 'sidecar.json'
    try:
        sidecar = json.loads(path.read_text(encoding='utf-8'))
        config = json.loads((gemini / 'config.json').read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        print(f'unreadable: {type(error).__name__}: {error}')
        return 1
    if set(sidecar) - SIDECAR_FIELDS:
        problems.append(f'fields beyond the contract: {sorted(set(sidecar) - SIDECAR_FIELDS)}')
    if 'cwd' in sidecar:
        problems.append('a "cwd" field')
    if not {'command', 'args', 'restart_policy'} <= set(sidecar):
        problems.append(f'missing fields: {sorted({"command", "args", "restart_policy"} - set(sidecar))}')
    args = sidecar.get('args') or []
    if sidecar.get('restart_policy') != 'on-failure':
        problems.append(f'restart_policy {sidecar.get("restart_policy")!r}')
    if not (isinstance(args, list) and module in args and 'sidecar' in args and '--project' in args
            and args[args.index('--project') + 1:args.index('--project') + 2] == [project]):
        problems.append(f'args do not run {module} sidecar --project {project}: {args}')
    if not Path(str(sidecar.get('command'))).is_absolute():
        problems.append(f'command not absolute: {sidecar.get("command")}')
    sidecars = config.get('sidecars') or {}
    if sidecars.get(identifier) != {'enabled': True}:
        problems.append(f'config.json sidecars.{identifier} = {sidecars.get(identifier)!r}')
    if config.get('unrelated676') != {'keep': [1, 2]} or sidecars.get(OTHER) != {'enabled': False} \
            or not (gemini / 'sidecars' / OTHER / 'sidecar.json').is_file():
        problems.append('an unrelated key or Sidecar changed')
    print(f'sidecars/{identifier}/sidecar.json fields {sorted(sidecar)}, restart_policy '
          f'{sidecar.get("restart_policy")}, args {args[-4:]}; config.json sidecars {sorted(sidecars)}; '
          f'unrelated kept: {"an unrelated key or Sidecar changed" not in problems}; problems: {problems or "none"}')
    return 1 if problems else 0


def sidecar_removed(gemini: Path, identifier: str, output: Path) -> int:
    config = json.loads((gemini / 'config.json').read_text(encoding='utf-8'))
    try:
        removed = json.loads(output.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        removed = None
    gone = not (gemini / 'sidecars' / identifier).exists() and identifier not in (config.get('sidecars') or {})
    kept = config.get('unrelated676') == {'keep': [1, 2]} and (config.get('sidecars') or {}).get(OTHER) == \
        {'enabled': False} and (gemini / 'sidecars' / OTHER / 'sidecar.json').is_file()
    print(f'sidecars/{identifier} and its config.json entry gone: {gone}; unrelated key and Sidecar kept: {kept}; '
          f'uninstall reported: {[Path(item).name if "register_agentapi" in item else item.replace(str(gemini), "<gemini>") for item in (removed or [])]}')
    return 0 if gone and kept else 1


# ---------------------------------------------------------------- records

def read_lines(path: Path) -> list:
    out = []
    for line in (path.read_text(encoding='utf-8', errors='replace').splitlines() if path.is_file() else []):
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def stamp(text: str) -> float | None:
    for form in ('%Y-%m-%dT%H:%M:%S.%f%z', '%Y-%m-%dT%H:%M:%S%z'):
        try:
            return datetime.strptime(text, form).timestamp()
        except ValueError:
            pass
    return None


def host_log(log: Path) -> dict:
    """host.log facts (each timed): served calls, guidance, handshake, registrations, pushes and failed pushes."""
    found = {key: [] for key in ('calls', 'guided', 'handshake_ok', 'handshake_kept', 'handshake_refused',
                                 'registered', 'pushed', 'failed', 'other_notice', 'sidecar')}
    for line in (log.read_text(encoding='utf-8', errors='replace').splitlines() if log.is_file() else []):
        head, _, rest = line.partition(' ')
        when = stamp(head)
        if when is None:
            continue
        item = {'time': when, 'line': rest}
        call = re.match(r'subagents-call finished id=\S+ tool=(\S+) feature=(\S+) seconds=\S+ outcome=(\S+)', rest)
        if call:
            found['calls'].append({'time': when, 'tool': call[1], 'feature': call[2], 'outcome': call[3]})
        elif rest.startswith('subagents-notice no agentapi yet: guided this conversation'):
            found['guided'].append(item)
        elif rest == 'subagents-notice agentapi handshake registered':
            found['handshake_ok'].append(item)
        elif rest == 'subagents-notice agentapi handshake kept the registered one':
            found['handshake_kept'].append(item)
        elif rest.startswith('subagents-notice agentapi handshake'):
            found['handshake_refused'].append(item)
        elif rest == 'subagents-notice agentapi registered':
            found['registered'].append(item)
        elif (pushed := re.match(r'subagents-notice pushed=(\d+)', rest)):
            found['pushed'].append({'time': when, 'count': int(pushed[1])})
        elif rest.startswith('subagents-notice push failed'):
            found['failed'].append(item)
        elif rest.startswith('subagents-notice'):
            found['other_notice'].append(item)
        elif rest.startswith('subagents sidecar'):
            found['sidecar'].append(item)
    return found


def feature_of(arguments: object):
    if not isinstance(arguments, dict):
        return None, {}
    if arguments.get('action') == 'execute':
        inner = arguments.get('arguments')
        return arguments.get('feature'), inner if isinstance(inner, dict) else {}
    return arguments.get('action'), {}


def has_outside_prompts(text: str | None, marker: str) -> bool:
    """A line holding ``marker`` and no README step tag (a prompt names its tag): the fallback reading."""
    return bool(text) and any(marker in line and not TAG.search(line) for line in text.splitlines())


class Judge:
    """Shared reading and printing for one project."""

    def __init__(self, label: str, plugin: str, project: Path, out: Path, keep: list) -> None:
        self.label, self.plugin, self.project, self.out = label, plugin, project, out
        self.results = []
        work = project / '.verify-676'
        session_file = project / '676-session.txt'
        plugin_dir = project / '.agents' / 'plugins' / plugin
        self.scan_file = work / 'token-scan.json'
        keep = keep + [work / 'hooks.jsonl', self.scan_file, session_file,
                       *(plugin_dir / name for name in ('plugin.json', 'mcp_config.json', 'hooks.json'))]
        for path in keep:
            if path.is_file():
                destination = out / path.relative_to(project)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, destination)
        self.capture = sorted(read_lines(work / 'hooks.jsonl'), key=lambda record: record.get('time', 0))
        self.session = session_file.read_text(encoding='utf-8', errors='replace') if session_file.is_file() else None
        for record in self.capture:
            document = record.get('input') if isinstance(record.get('input'), dict) else {}
            record['_in'] = document
            tag = TAG.search(str(document.get('lastUserInput') or ''))
            record['_step'] = int(tag[2]) if tag else None
        tagged = [record for record in self.capture if record['_step'] is not None]
        self.top = tagged[0]['_in'].get('conversationId') if tagged else None
        self.records = [record for record in self.capture if record['_in'].get('conversationId') == self.top]
        self.stops = [record for record in self.records if record.get('event') == 'Stop']
        # host-tool PreToolUse of every conversation, in order
        self.pre = []
        for record in self.capture:
            document = record['_in']
            call = document.get('toolCall') if isinstance(document.get('toolCall'), dict) else {}
            name = call.get('name')
            if record.get('event') == 'PreToolUse' and isinstance(name, str) and name.startswith(f'mcp_{plugin}_'):
                feature, arguments = feature_of(call.get('args'))
                self.pre.append({'time': record.get('time', 0), 'conversation': document.get('conversationId'),
                                 'tool': name.rsplit('_', 1)[-1], 'feature': feature, 'arguments': arguments,
                                 'step': record['_step']})
        self.mine = [item for item in self.pre if item['conversation'] == self.top]
        self.commands = [record for record in self.records if record.get('event') == 'PostToolUse'
                         and (record['_in'].get('toolCall') or {}).get('name') == RUN_COMMAND]
        self.transcript_text, self.transcript_path = None, None
        paths = [record['transcript']['path'] for record in self.records if isinstance(record.get('transcript'), dict)]
        if paths:
            self.transcript_path = Path(paths[-1])
            try:
                self.transcript_text = self.transcript_path.read_text(encoding='utf-8', errors='replace')
                (out / 'transcript_full.jsonl').write_text(self.transcript_text, encoding='utf-8')
            except OSError as error:
                self.transcript_error = type(error).__name__

    # ------------------------------------------------ printing

    def check(self, name: str, ok: bool, detail: str) -> None:
        self.results.append(bool(ok))
        print(f'CHECK 676 {self.label}{name}: {"PASS" if ok else "FAIL"} ({detail})')

    def fact(self, text: str) -> None:
        print(f'FACT 676 {self.label}: {text}')

    def done(self) -> int:
        passed = all(self.results) and bool(self.results)
        print(f'RESULT {self.label} {"PASS" if passed else "FAIL"}')
        return 0 if passed else 1

    # ------------------------------------------------ turns and markers

    def step_start(self, step: int) -> float | None:
        times = [record['time'] for record in self.records if record['_step'] == step]
        return min(times) if times else None

    def next_step_after(self, when: float) -> float:
        """The first hook of a later user step (a higher tag) after ``when``; inf when none."""
        steps = [record['_step'] for record in self.records if record['time'] <= when and record['_step'] is not None]
        current = max(steps) if steps else 0
        later = [record['time'] for record in self.records if record['time'] > when and record['_step'] is not None
                 and record['_step'] > current]
        return min(later) if later else float('inf')

    def counts(self, key: str, start: float, end: float) -> tuple:
        """(count at the last readable record at or before start, highest readable count in (start, end]) or None."""
        readable = [(record['time'], record['transcript']['markers'][key]) for record in self.records
                    if isinstance(record.get('transcript'), dict) and record['transcript'].get('readable')]
        if not readable:
            return None
        before = [count for when, count in readable if when <= start]
        within = [count for when, count in readable if start < when <= end]
        return (before[-1] if before else 0, max(within) if within else None)

    def appeared(self, key: str, marker: str, start: float, end: float) -> tuple[bool, str]:
        """Whether ``marker`` newly appeared in the transcript between ``start`` and ``end``, and how that was seen."""
        seen = self.counts(key, start, end)
        if seen is not None and seen[1] is not None:
            return seen[1] > seen[0], f'capture-676 transcript count {seen[0]} -> {seen[1]}'
        for name, text in (('live transcript', self.transcript_text), ('session file', self.session)):
            if text is not None:
                found = has_outside_prompts(text, marker)
                return found, f'no capture count in the window; {name}: a line with it and no step tag: {found}'
        return False, 'no transcript count, no readable transcript and no session file'

    def idle_before(self, start: float, end: float) -> list:
        return [record for record in self.stops if start < record['time'] < end]

    def waits_between(self, start: float, end: float) -> list:
        return [item for item in self.mine if start < item['time'] < end and item['feature'] in ('wait', 'status')]

    # ------------------------------------------------ shared criteria

    def environment_facts(self, log: dict) -> None:
        servers = [record['server'] for record in self.capture if isinstance(record.get('server'), dict)]
        readable = [server for server in servers if server.get('found') and server.get('environment_readable')]
        names = sorted({name for server in readable for name in server.get('antigravity_names', [])})
        self.fact(f'MCP server start environment read in {len(readable)} of {len(servers)} hook runs; ANTIGRAVITY_* '
                  f'names it got: {names or "none"} (672: none)')
        self.fact(f'ANTIGRAVITY_* names in hook environments: '
                  f'{sorted({n for r in self.capture for n in r.get("env_names", []) if n.upper().startswith("ANTIGRAVITY_")}) or "none"}')
        events = {}
        for record in self.records:
            events[record.get('event')] = events.get(record.get('event'), 0) + 1
        self.fact(f'capture records: {len(self.capture)}; served conversation: {self.top}; its hook events: {events}; '
                  f'steps seen: {sorted({r["_step"] for r in self.records if r["_step"] is not None})}; host-tool '
                  f'PreToolUse: {[(item["tool"], item["feature"], item["step"]) for item in self.pre]}')
        readable_t = [r for r in self.records if isinstance(r.get('transcript'), dict) and r['transcript'].get('readable')]
        self.fact(f'transcriptPath in hook inputs: {self.transcript_path is not None}; readable by capture-676 in '
                  f'{len(readable_t)} of {len(self.records)} hook runs; live transcript readable by judge: '
                  f'{self.transcript_text is not None}{"" if self.transcript_text is not None or self.transcript_path is None else " (" + getattr(self, "transcript_error", "?") + ")"}; '
                  f'session file: {"present" if self.session is not None else "absent (optional)"}')
        if readable_t:
            self.fact(f'marker counts in the transcript at the last hook run: {readable_t[-1]["transcript"]["markers"]}')
        self.fact('host.log: ' + '; '.join(f'{key} {len(value)}' for key, value in log.items() if key != 'calls')
                  + f'; pushed counts {[item["count"] for item in log["pushed"]]}; failed '
                  f'{[item["line"] for item in log["failed"]]}; refused {[item["line"] for item in log["handshake_refused"]]}')
        if any('capture_error' in record for record in self.capture):
            self.fact(f'capture errors: {sorted({r["capture_error"] for r in self.capture if "capture_error" in r})}')

    def guidance_and_handshake(self, log: dict, first_call: float | None) -> None:
        """The hook guided the served conversation once; its run_command handed agentapi over before the first call."""
        step1 = self.step_start(1)
        guides = [record for record in self.records if record.get('event') in ('SessionStart', 'PreInvocation')]
        no_guidance, how_ng = (self.appeared('no_guidance', 'NO GUIDANCE 676', step1, self.next_step_after(step1))
                               if step1 is not None else (False, 'no step 1'))
        self.check('1-guided', len(log['guided']) == 1 and step1 is not None and not no_guidance,
                   f'host.log "guided this conversation to register-agentapi" lines: {len(log["guided"])}; '
                   f'SessionStart/PreInvocation hooks of the served conversation: '
                   f'{[(r["event"], r["_step"]) for r in guides]}; the model said NO GUIDANCE 676 in step 1: '
                   f'{no_guidance} ({how_ng})')
        registered = log['handshake_ok'][:1]
        ordered = bool(registered) and bool(log['guided']) and log['guided'][0]['time'] - SLACK <= registered[0]['time'] \
            and (first_call is None or registered[0]['time'] <= first_call + SLACK)
        runs = [record for record in self.commands if 'register_agentapi.py' in json.dumps(record['_in'].get('toolCall'))]
        sandbox = sorted({f'{key}={value}' for record in runs
                          for key, value in ((record['_in'].get('toolCall') or {}).get('args') or {}).items()
                          if 'sandbox' in key.lower()})
        took, how_took = (self.appeared('took', 'host took agentapi', step1, self.next_step_after(step1))
                          if step1 is not None else (False, 'no step 1'))
        self.fact(f'run_command PostToolUse naming register_agentapi.py: {len(runs)} (steps {[r["_step"] for r in runs]}); '
                  f'their sandbox arguments: {sandbox or "none recorded"}; "host took agentapi" appeared in step 1: '
                  f'{took} ({how_took})')
        self.check('2-handshake', len(log['handshake_ok']) == 1 and len(log['registered']) >= 1
                   and not log['handshake_refused'] and ordered and not log['sidecar'],
                   f'handshake registered lines {len(log["handshake_ok"])}, agentapi registered lines '
                   f'{len(log["registered"])}, refused {len(log["handshake_refused"])}, Sidecar lines '
                   f'{len(log["sidecar"])} (--no-sidecar: 0); after the guidance and before the first host-tool call: '
                   f'{ordered}')

    def woken(self, label: str, word: str, key: str, after: float, idle_stop: float | None, log: dict) -> list:
        """Stops of the served conversation after ``after`` and before the next user step, and the wake word."""
        until = self.next_step_after(after)
        woke = [record for record in self.stops if after - SLACK < record['time'] < until]
        start = idle_stop if idle_stop is not None else after
        said, how = self.appeared(key, word, start, until)
        self.fact(f'woken Stops\' lastUserInput carries a step tag: '
                  f'{[bool(TAG.search(str(r["_in"].get("lastUserInput") or ""))) for r in woke]}')
        self.check(label, len(woke) >= max(1, len(log['pushed'])) and said,
                   f'Stops of the served conversation after the event and before the next user step: {len(woke)} '
                   f'(pushes {len(log["pushed"])}); {word} appeared in those turns: {said} ({how})')
        return woke

    def token_scan(self, label: str, step: int) -> None:
        try:
            scan = json.loads(self.scan_file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            scan = None
        runs = [record['_step'] for record in self.commands
                if 'token_scan676.py' in json.dumps(record['_in'].get('toolCall'))]
        self.fact(f'token scan run_command PostToolUse in steps {runs}; result: '
                  f'{ {k: v for k, v in (scan or {}).items() if k != "roots"} if scan else "ABSENT"}')
        ok = bool(scan) and scan.get('token_present') and scan.get('files', 0) > 0 and scan.get('hits') == []
        self.check(label, ok, f'{self.scan_file.relative_to(self.project)}: token in the conversation\'s shell: '
                              f'{(scan or {}).get("token_present")}; regular files read: {(scan or {}).get("files")}; '
                              f'files holding the token: {(scan or {}).get("hits")}')


def judge_g(project: Path, out: Path) -> int:
    """Criterion A: graftling's independent host."""
    data = project / '.agents-control'
    agents_dir = data / 'control' / 'agents'
    log_path = data / 'host.log'
    judge = Judge('a', 'graftling', project, out, [log_path, data / 'antigravity-host.json',
                                                   *sorted(agents_dir.glob('*.json'))])
    log = host_log(log_path)
    judge.environment_facts(log)
    records = [json.loads(path.read_text(encoding='utf-8')) for path in sorted(agents_dir.glob('*.json'))]
    creates = [item for item in judge.mine if item['feature'] == 'create']
    judge.guidance_and_handshake(log, creates[0]['time'] if creates else None)
    children = sorted((record for record in records if (record.get('creator') or {}).get('session') == judge.top
                       and record.get('runtime') == 'claude'), key=lambda record: record.get('created_at', 0))
    judge.check('3-child', len(creates) == 1 and len(children) == 1,
                f'create calls by the served conversation: {len(creates)}; its Claude children: {len(children)}')
    if not (creates and children):
        judge.token_scan('10-no-token-file', 4)
        return judge.done()
    child, created = children[0], creates[0]['time']
    execution = (child.get('executions') or [{}])[-1]
    ended = execution.get('ended_at') or 0
    judge.check('4-child-ended', execution.get('outcome') == 'completed'
                and '676-A-CHILD' in (execution.get('last_message') or '') and ended > created,
                f'{child.get("agent")}: outcome {execution.get("outcome")}, reply {execution.get("last_message")!r}, '
                f'ended {ended - created:.1f} s after the create')
    idle = judge.idle_before(created, ended)
    waits = judge.waits_between(created, ended + 600)
    judge.check('5-idle-before-end', bool(idle) and not waits,
                f'Stops of the served conversation between the create and the child\'s end: {len(idle)}; wait or '
                f'status calls by it after the create: {len(waits)}')
    pushes = [item for item in log['pushed'] if item['time'] >= ended - SLACK]
    judge.check('6-pushed', len(log['pushed']) == 1 and len(pushes) == 1 and pushes[0]['count'] == 1
                and not log['failed'] and execution.get('notification') == 'delivered',
                f'host.log pushed lines: {len(log["pushed"])} (after the end: {len(pushes)}, counts '
                f'{[item["count"] for item in log["pushed"]]}); failed pushes: {len(log["failed"])}; the end\'s '
                f'notification: {execution.get("notification")}')
    calls_between = [call for call in log['calls'] if pushes and ended - SLACK <= call['time'] <= pushes[0]['time']]
    judge.check('7-push-not-a-result', bool(pushes) and not calls_between,
                f'host-tool calls served between the end and the push: {len(calls_between)}')
    woke = judge.woken('8-woken', 'WOKE-676-A', 'woke_a', ended, idle[-1]['time'] if idle else None, log)
    step3 = judge.step_start(3)
    later = [item for item in judge.mine if step3 is not None and item['time'] >= step3 and item['feature'] == 'discover']
    none_left, how = (judge.appeared('no_main_notices', 'no main_notices', later[0]['time'], judge.next_step_after(later[0]['time']))
                      if later else (False, 'no discover in step 3'))
    judge.check('9-no-repeat', bool(woke) and bool(later) and none_left and len(log['pushed']) == 1,
                f'discover in step 3: {len(later)}; the model answered "no main_notices": {none_left} ({how}); '
                f'pushes in all: {len(log["pushed"])}')
    judge.token_scan('10-no-token-file', 4)
    return judge.done()


def judge_t(project: Path, out: Path, graph_file: Path, setup_facts: Path, reused: Path) -> int:
    """Criteria B (GraphTraj's Main host) and C (668: reused 672 evidence + setup's quick regression)."""
    data = project / '.graphtraj'
    log_path = data / 'antigravity-host' / 'host.log'
    inboxes = sorted(data.glob('**/main-sessions/inbox/*'))
    worldline = sorted(path for path in data.glob('**/worldline/**/*') if path.is_file())
    configs = [path for path in (data / 'core' / 'config.yml', data / 'config.yml') if path.is_file()]
    judge = Judge('b', 'graphtraj', project, out, [log_path, *inboxes, *worldline, *configs])
    log = host_log(log_path)
    judge.environment_facts(log)
    swarms = [item for item in judge.mine if item['tool'] == 'tasks' and item['feature'] == 'swarm']
    judge.guidance_and_handshake(log, swarms[0]['time'] if swarms else None)
    served = [call for call in log['calls'] if call['feature'] == 'swarm' and call['outcome'] == 'ok']
    judge.check('3-swarm', len(swarms) == 1 and len(served) == 1,
                f'swarm calls by the served conversation: {len(swarms)}; host.log swarm served ok: {len(served)}')
    queue = next((path for path in inboxes if path.suffix == '.jsonl'), None)
    notices = read_lines(queue) if queue else []
    cursor_file = queue.with_suffix('.cursor') if queue else None
    cursor = int(cursor_file.read_text().strip() or 0) if cursor_file and cursor_file.is_file() else 0
    kinds = [(notice.get('event') or {}).get('event') for notice in notices]
    judge.fact(f'Main queue {queue.name if queue else None}: {len(notices)} lines, consumed up to {cursor}; kinds {kinds}')
    reports = [notice for notice in notices if 'report' in str((notice.get('event') or {}).get('event'))]
    ends = [notice for notice in notices if (notice.get('event') or {}).get('event') in END_EVENTS]
    ids = [notice.get('id') for notice in notices]
    judge.check('4-notices', len(reports) >= 1 and len(ends) >= 1,
                f'report notices: {len(reports)}; end notices: {len(ends)} (submit_result is left out: README)')
    first = min((notice.get('at', 0) for notice in notices), default=0)
    idle = judge.idle_before(swarms[0]['time'], first) if swarms and notices else []
    waits = judge.waits_between(swarms[0]['time'], first + 600) if swarms and notices else []
    judge.check('5-idle-before-notice', bool(idle) and not waits,
                f'Stops of the served conversation between the swarm call and the first notice: {len(idle)}; '
                f'wait or status calls by it after the swarm: {len(waits)}')
    once = len(ids) == len(set(ids)) and cursor == len(notices)
    pushed = sum(item['count'] for item in log['pushed'])
    early = [item for item in log['pushed'] if item['time'] < first - SLACK]
    judge.check('6-pushed-once', bool(notices) and once and pushed == len(notices) and not early and not log['failed'],
                f'each notice queued once: {len(ids) == len(set(ids))} (lines {len(ids)}, ids {len(set(ids))}); all '
                f'consumed: {cursor == len(notices)}; notices pushed per host.log: {pushed} of {len(notices)}; pushes '
                f'before the first notice: {len(early)}; failed pushes: {len(log["failed"])}')
    last = max((item['time'] for item in log['pushed']), default=None)
    calls_between = [call for call in log['calls'] if last is not None and first - SLACK <= call['time'] <= last]
    judge.check('7-push-not-a-result', last is not None and not calls_between,
                f'host-tool calls served between the first notice and the last push: {len(calls_between)}')
    if notices:
        judge.woken('8-woken', 'WOKE-676-B', 'woke_b', first, idle[-1]['time'] if idle else None, log)
    else:
        judge.check('8-woken', False, 'no queued notice')
    judge.token_scan('9-no-token-file', 3)
    verdict_b = judge.done()

    # C: 668, reused real-host evidence (672 RESULT c) and setup's quick non-agy regression.
    judge.label, judge.results = 'c', []
    retained = reused.read_text(encoding='utf-8', errors='replace') if reused.is_file() else ''
    judge.check('1-reused-672', 'RESULT c PASS' in retained and 'c3-517-refused: PASS' in retained,
                f'{reused.name}: RESULT c PASS: {"RESULT c PASS" in retained}; 517 refused in the real agy session: '
                f'{"c3-517-refused: PASS" in retained} (reused evidence, Task 672 judge-1)')
    config_text = '\n'.join(path.read_text(encoding='utf-8') for path in configs)
    exempt = bool(re.search(r'task_graph:\s*\n\s+exempt_tasks:\s*\n?\s*(-\s*)?\[?\s*[\'"]516[\'"]', config_text))
    judge.check('2-config', exempt, f'{[str(path.relative_to(project)) for path in configs]} names task_graph.'
                                    f'exempt_tasks ["516"]: {exempt}')
    facts = setup_facts.read_text(encoding='utf-8', errors='replace') if setup_facts.is_file() else ''
    lines = [line for line in facts.splitlines() if line.startswith('668 ')]
    for line in lines:
        judge.fact(f'setup: {line}')
    graph = json.loads(graph_file.read_text(encoding='utf-8')) if graph_file.is_file() else {}
    tasks = {str(task.get('task_id')): task for task in (graph.get('tasks') or [])}
    deps = {key: [str(item) for item in (tasks[key].get('dependencies') or [])] for key in tasks}
    written = [path.name for path in worldline if re.search(r'"517"|task_id: .?517', path.read_text(errors='replace'))]
    judge.check('3-regression', any('517 refused' in line and 'no upstream dependencies' in line for line in lines)
                and deps.get('516') == [] and deps.get('518') == ['1'] and '517' not in tasks and not written
                and not list(data.glob('**/tasks/517-*')),
                f'public task graph {sorted(tasks)}: 516 deps {deps.get("516")}, 518 deps {deps.get("518")}, 517 '
                f'present {"517" in tasks}; Worldline files naming 517: {written}; setup refused 517 with "no upstream '
                f'dependencies": {any("517 refused" in line and "no upstream dependencies" in line for line in lines)}')
    return judge.done() | verdict_b


if __name__ == '__main__':
    command, rest = sys.argv[1], sys.argv[2:]
    if command == 'add-capture':
        add_capture(Path(rest[0]), *rest[1:6])
    elif command == 'groups':
        groups(Path(rest[0]))
    elif command == 'same-matchers':
        sys.exit(same_matchers(Path(rest[0])))
    elif command == 'sidecar-seed':
        sys.exit(sidecar_seed(Path(rest[0])))
    elif command == 'sidecar-written':
        sys.exit(sidecar_written(Path(rest[0]), rest[1], rest[2], rest[3]))
    elif command == 'sidecar-removed':
        sys.exit(sidecar_removed(Path(rest[0]), rest[1], Path(rest[2])))
    elif command == 'judge' and rest[0] == 'g':
        sys.exit(judge_g(Path(rest[1]), Path(rest[2])))
    elif command == 'judge' and rest[0] == 't':
        sys.exit(judge_t(Path(rest[1]), Path(rest[2]), Path(rest[3]), Path(rest[4]), Path(rest[5])))
    else:
        sys.exit(f'unknown command {sys.argv[1:]}')
