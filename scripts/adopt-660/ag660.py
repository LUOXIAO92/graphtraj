"""Task 660 helpers of steps.zsh. Run with -I. Nothing here starts Antigravity or runs agy (red line D1.3).

  predict <project> <production python> <out>      (a venv holding the new wheels)
      The product's own preview of GraphTraj's Antigravity host configuration --write for <project>
      (graphtraj.runtimes.antigravity.host.configuration_material), as production's python would write
      it, merged with any existing file exactly as write_adoption merges. Writes each predicted file to
      <out>/<path with / as __>, <out>/state.json (present before or not) and prints one line per file:
      NEW / SAME / CHANGES, then the directories --write would create. Nothing is written in <project>.
  compare <project> <out>
      Each predicted file equals the project's file as JSON (EQUAL / DIFF / MISSING); exit 1 on any other.
  snapshot <harness> <out.json>
      Read-only state before the user's agy session: Main continuity, every Main inbox (lines, cursor),
      the subagents Agent records (sha256), every Runner session file (size, mtime), host.log's size.
  judge <harness> <before.json> <claude main session> <epoch> <label>
      CHECK lines for Ar (see steps.zsh): what the Antigravity host served after <epoch>, and what changed.
"""
import hashlib
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

AG = Path('.graphtraj') / 'antigravity-host'
READS = {('subagents', 'discover'), ('subagents', 'describe'), ('subagents', 'status'),
         ('tasks', 'discover'), ('tasks', 'describe'), ('tasks', 'task_graph')}
CALL = re.compile(r'^(\S+) subagents-call finished id=\S+ tool=(\S+) feature=(\S+) seconds=\S+ outcome=(\S+)')


def rel(project: Path, path: str) -> str:
    return str(Path(path).relative_to(project))


def predict(project: str, python: str, out: str) -> int:
    from graftling.claude.plugin import _existing_document, _merged
    from graphtraj.runtimes.antigravity.host import configuration_material

    root = Path(project).resolve()
    sys.executable = python   # this scratch venv is not the one production serves from
    material = configuration_material(root)
    target = Path(out)
    target.mkdir(parents=True, exist_ok=True)
    state, created = {}, set()
    for path in sorted(material):
        name = rel(root, path)
        current = _existing_document(Path(path))
        predicted = _merged(current, material[path]) if current is not None else material[path]
        (target / name.replace('/', '__')).write_text(json.dumps(predicted, indent=2) + '\n', encoding='utf-8')
        state[name] = Path(path).exists()
        word = 'NEW    ' if current is None else ('SAME   ' if predicted == current else 'CHANGES')
        print(f'{word} {name}')
        for parent in Path(path).parents:
            if parent == root or parent.exists():
                break
            created.add(rel(root, str(parent)))
    (target / 'state.json').write_text(json.dumps({'files': state, 'created_dirs': sorted(created)}, indent=2) + '\n')
    print('directories --write creates:', ' '.join(sorted(created)) or 'none')
    server = material[str(root / '.agents/plugins/graphtraj/mcp_config.json')]['mcpServers']['graphtraj']
    print('mcp_config graphtraj:', server['command'], ' '.join(server['args']), '| cwd', server['cwd'],
          '| tools', sorted(server['tools']))
    hooks = material[str(root / '.agents/plugins/graphtraj/hooks.json')]
    print('hooks.json groups:', {group: sorted(events) for group, events in hooks.items()})
    print('host config:', json.dumps(material[str(root / AG / 'config.json')], sort_keys=True))
    return 0


def compare(project: str, out: str) -> int:
    root, target = Path(project).resolve(), Path(out)
    code = 0
    for name in json.loads((target / 'state.json').read_text())['files']:
        want = json.loads((target / name.replace('/', '__')).read_text())
        path = root / name
        if not path.is_file():
            print(f'MISSING {name}')
            code = 1
            continue
        same = json.loads(path.read_text(encoding='utf-8')) == want
        print(f'{"EQUAL  " if same else "DIFF   "} {name}')
        code |= not same
    return code


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def runner_of(harness: Path) -> Path:
    from graphtraj.workspace.runner_project import discover_runner_directory
    return discover_runner_directory(harness)


def snapshot_of(harness: Path) -> dict:
    runner = runner_of(harness)
    main = runner / 'main-sessions'
    continuity = main / 'continuity.jsonl'
    inbox = {}
    for path in sorted((main / 'inbox').glob('*.jsonl')):
        cursor = path.with_suffix('.cursor')
        inbox[path.name] = [len(path.read_text(encoding='utf-8').splitlines()),
                            cursor.read_text().strip() if cursor.exists() else '0']
    # Content (canonical JSON) and bytes: a read may rewrite a record in the product's own serialization
    # (graftling AgentControl._locked writes indent=2, sort_keys when the text differs) without changing it.
    agents, raw, ident = {}, {}, {}
    for path in sorted((harness / '.graphtraj' / 'swarm' / 'control' / 'agents').glob('*.json')):
        raw[path.name] = sha(path)
        record = json.loads(path.read_text(encoding='utf-8'))
        agents[path.name] = digest(record)
        ident[path.name] = digest(identity(record))
    sessions = {}
    for path in sorted((runner / 'sessions').rglob('*')):
        if path.is_file() and not path.is_symlink():
            info = path.stat()
            sessions[str(path.relative_to(runner))] = [info.st_size, info.st_mtime_ns]
    log = harness / AG / 'host.log'
    return {'continuity': sha(continuity) if continuity.exists() else None,
            'last_claim': (lambda c: c and {k: c[k] for k in ('runtime', 'session', 'entry')})(last_claim(continuity)),
            'inbox': inbox, 'agents': agents, 'agents_raw': raw, 'agents_ident': ident, 'sessions': sessions,
            'host_log_size': log.stat().st_size if log.exists() else 0}


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


# What a read's own housekeeping may change in an Agent record (graftling AgentControl._locked -> _reconcile:
# ending an execution whose owner died, releasing a dead wait or push holder; delivery settling). Any Main's
# status read does this, the Claude Main's [A-c] included, so it is not evidence of agy. A new execution (a send
# or resume), a new Agent or any other field is.
HOUSEKEEPING = ('state', 'ended_at', 'outcome', 'terminal_confirmed', 'error', 'diagnostic', 'notification',
                'wait_released', 'push_deferred', 'push_holder', 'process')


def identity(record: dict) -> dict:
    executions = record.get('executions') if isinstance(record.get('executions'), list) else []
    return {**{key: value for key, value in record.items() if key != 'executions'},
            'executions': [{key: value for key, value in execution.items() if key not in HOUSEKEEPING}
                           for execution in executions if isinstance(execution, dict)]}


# Runner member Session files a Runner budget timer or parent-notice delivery writes on its own schedule
# (graphtraj.execution.budget_idle_timer: budget-timer.yml; deliver_parent_notices: parent-notices.jsonl).
TIMER_FILES = re.compile(r'^(budget-timer\.yml(\..*)?|parent-notices\.jsonl)$')


def parent_runtime(runner: Path, session_dir: str):
    try:
        import yaml
        mapping = yaml.safe_load((runner / 'sessions' / session_dir / 'mapping.yml').read_text(encoding='utf-8'))
        return ((mapping or {}).get('parent_connection') or {}).get('runtime')
    except (OSError, ValueError, AttributeError):
        return None
    except Exception:
        return None


def last_claim(continuity: Path):
    if not continuity.exists():
        return None
    lines = [line for line in continuity.read_text(encoding='utf-8').splitlines() if line.strip()]
    return json.loads(lines[-1]) if lines else None


def judge(harness: str, before_file: str, main: str, epoch: str, label: str) -> int:
    root = Path(harness)
    before, now = json.loads(Path(before_file).read_text()), snapshot_of(root)
    failed = [0]

    def check(name: str, ok: bool, detail: str) -> None:
        print(f'CHECK 660 {label} {name}: {"PASS" if ok else "FAIL"} ({detail})')
        failed[0] |= not ok

    log = root / AG / 'host.log'
    text = log.read_text(encoding='utf-8') if log.exists() else ''
    calls, refused = [], []
    for line in text.splitlines():
        found = CALL.match(line)
        if found and datetime.strptime(found[1], '%Y-%m-%dT%H:%M:%S.%f%z').timestamp() >= float(epoch):
            calls.append((found[2], found[3], found[4]))
        elif 'refused' in line:
            refused.append(line[:200])
    print(f'host.log {log}: {len(calls)} calls since the agy session began: {calls}')
    for line in refused[-6:]:
        print(f'  host.log refusal line (information): {line}')
    served = {(tool, feature) for tool, feature, outcome in calls if outcome == 'ok'}
    check('the Antigravity host served tasks task_graph', ('tasks', 'task_graph') in served,
          f'served ok: {sorted(served)}')
    check('the Antigravity host served subagents status', ('subagents', 'status') in served,
          f'served ok: {sorted(served)}')
    other = sorted({(tool, feature) for tool, feature, _ in calls} - READS)
    check('the agy session made only read calls (no create, send, resume, interrupt, reply, retire, swarm, ...)',
          not other, f'other calls: {other or "none"}')
    claim = last_claim(runner_of(root) / 'main-sessions' / 'continuity.jsonl')
    check('Main continuity unchanged: no Antigravity claim', now['continuity'] == before['continuity'],
          f'last claim now {now["last_claim"]}; before {before["last_claim"]}')
    check(f'the Claude Main {main} is still the current Main',
          bool(claim) and claim.get('runtime') == 'claude' and claim.get('session') == main,
          f'{claim and {k: claim[k] for k in ("runtime", "session", "entry")}}')
    if claim and claim.get('runtime') == 'antigravity':
        print('RECOVERY: the agy session claimed Main. The open Claude Code process cannot take control back '
              '(main-continued). The USER /exits the Claude Main and runs claude --continue; its first control '
              'call claims Main again and the notices queued for the agy conversation move to it.')
    controls = bool(other)   # agy can create, send to, resume or dispatch only through a control call to its host
    runner = runner_of(root)
    print(f'what A\'s snapshot holds, and where the live Claude Main\'s own activity writes (correction 1):')
    print(f'  in the snapshot: {runner}/main-sessions/continuity.jsonl, {runner}/main-sessions/inbox/*.jsonl and '
          f'.cursor, .graphtraj/swarm/control/agents/*.json, every file under {runner}/sessions/, {AG}/host.log')
    print(f'  NOT in it: the Claude Main\'s Stop hook and checker records {runner}/main-sessions/finalize_<sha>/ '
          f'(session.yml, stop-events.jsonl, checks/<child>/), claude-stop-skips.jsonl, and the Claude transcripts '
          f'(outside the project). The Claude Main\'s inbox and its cursor are in it, as information only.')
    new_agents = sorted(set(now['agents']) - set(before['agents']))
    changed_agents = sorted(name for name in set(now['agents']) & set(before['agents'])
                            if now['agents'][name] != before['agents'][name])
    before_ident = before.get('agents_ident', {})
    real = sorted(name for name in changed_agents if now['agents_ident'].get(name) != before_ident.get(name))
    kept = sorted(set(changed_agents) - set(real))
    rewritten = sorted(name for name in set(now['agents_raw']) & set(before.get('agents_raw', {}))
                       if now['agents_raw'][name] != before['agents_raw'][name] and name not in changed_agents)
    if rewritten:
        print(f'INFO 660 {label} Agent records rewritten with the same content (the product\'s own serialization): {rewritten}')
    if kept:
        print(f'INFO 660 {label} Agent records whose execution state or delivery changed by a read\'s housekeeping '
              f'(any Main\'s status: an ended dead owner, a released wait, delivery settled; no new execution): {kept}')
    check('no Agent was created and no Agent record changed beyond a read\'s housekeeping (no new execution, '
          'no other field)', not new_agents and not real,
          f'new {new_agents or "none"}; changed {real or "none"}')
    new_files = sorted(set(now['sessions']) - set(before['sessions']))
    changed = sorted(name for name in set(now['sessions']) & set(before['sessions'])
                     if now['sessions'][name] != before['sessions'][name])
    touched: dict[str, list[str]] = {}
    for name in new_files + changed:
        parts = Path(name).parts   # sessions/<member>/<file...>
        touched.setdefault(parts[1] if len(parts) > 2 else '(top level)', []).append('/'.join(parts[2:]) or name)
    timers = {member: files for member, files in touched.items() if all(TIMER_FILES.match(f) for f in files)}
    active = {member: files for member, files in touched.items() if member not in timers}
    if timers:
        print(f'INFO 660 {label} Runner session files written by a budget timer or parent-notice delivery '
              f'(the Runner\'s own schedule, not agy): {timers}')
    by_agy = {member: files for member, files in active.items()
              if controls or parent_runtime(runner, member) == 'antigravity'}
    for member, files in active.items():
        if member not in by_agy:
            print(f'INFO 660 {label} member Session {member} wrote {files[:6]} in the window, NOT through agy: no '
                  f'control call reached the Antigravity host and its mapping names parent runtime '
                  f'{parent_runtime(runner, member)!r}. Main judges it (for example a budget notice resuming its parent).')
    check('no member execution was started or resumed by the agy session (a Runner member Session changed while the '
          'Antigravity host served a control call, or one dispatched from antigravity)',
          not by_agy, f'{ {m: f[:4] for m, f in by_agy.items()} or "none"}')
    inbox_new = {name: value for name, value in now['inbox'].items() if name not in before['inbox'] and value[0]}
    check('no notice was queued for the agy conversation (no new Main inbox with records)', not inbox_new,
          f'new inboxes with records: {inbox_new or "none"}')
    claude = hashlib.sha256(('claude:' + main).encode()).hexdigest() + '.jsonl'
    print(f'the Claude Main inbox {claude}: before {before["inbox"].get(claude)}, now {now["inbox"].get(claude)} '
          '(lines, cursor; information)')
    from graphtraj.execution.main_continuity import route_notice
    routed = route_notice(runner, {'runtime': 'claude', 'session': main})
    check('a notice for the Claude Main is still addressed to it (route_notice, read only)',
          routed.get('runtime') == 'claude' and routed.get('session') == main,
          f'{ {k: routed.get(k) for k in ("runtime", "session")} }')
    return failed[0]


if __name__ == '__main__':
    command, arguments = sys.argv[1], sys.argv[2:]
    if command == 'snapshot':
        Path(arguments[1]).write_text(json.dumps(snapshot_of(Path(arguments[0])), indent=1) + '\n')
        state = json.loads(Path(arguments[1]).read_text())
        print(f'snapshot: last claim {state["last_claim"]} | inboxes {len(state["inbox"])} | Agent records '
              f'{len(state["agents"])} | Runner session files {len(state["sessions"])} | host.log {state["host_log_size"]} bytes')
        sys.exit(0)
    sys.exit({'predict': predict, 'compare': compare, 'judge': judge}[command](*arguments))
