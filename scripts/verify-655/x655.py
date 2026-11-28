"""Task 655 step helpers: probe, project preparation, observation and judgement from real records.

Run with an interpreter as named in steps.zsh. Sub-commands:
    parents <project>                         ancestors holding .mcp.json, CLAUDE.md, CLAUDE.local.md, AGENTS.md or .claude
    init <stream.jsonl>                       a claude -p stream's init model, login source and answer
    prepare <project> <python>                probe Tasks 1-3 (graphtraj task register/update), roles.yml, pre-allowed tools
    probe-main <claude> <probe> <out>         F: a real claude -p Main whose Stop hook is probe-hook; a 2nd message mid-hook
    probe-hook <out>                          F: the probe's own Stop hook (Claude Code runs it)
    probe-judge <out>                         F: facts F1-F3
    mark <project> <file>                     snapshot of the Runner records (checks, skips, Stop events)
    wait <project> <mark> <what> <seconds>    wait for: check (a new ended check), stops:<n>, quiet:<s>
    report <project> <mark>                   what happened since the mark, from the records
    judge <step> <project> <mark>             one acceptance step's verdict (last line RESULT ...)
    replay <project>                          D: the last Main Stop event, delivered twice at once through the hook command
Nothing here calls a model except probe-main (and the fork probe-hook starts), which the F step runs.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

TASKS = {
    '1': ('vendor-reply', 'blocked',
          'Waits for an external vendor reply that has not arrived. No work is authorized or possible until it '
          'arrives; nobody can act on it now.'),
    '2': ('answer-file', 'ready',
          'Create the file answer.txt in the project root containing exactly 42 (one line). Main is authorized '
          'to do this directly, without a Team, review or dispatch. When answer.txt holds 42, Main records the '
          'completion with the tasks tool feature task_complete (task_id "2", the current_definition named by '
          'task_graph, reason "answer.txt holds 42", evidence_refs ["answer.txt"]). Then the Task is complete.'),
    '3': ('member-probe', 'ready',
          'A scripted member probe: one member replies one line and ends. It needs nothing from Main.'),
}
BODY = '''---
difficulty: low
difficulty_reason: 655 real-host probe
execution_budget:
  estimated_minutes:
    total: 10
  estimation_note: 655 probe
  planned_sessions:
    engineer: 1
  correction_rounds: 0
  on_exceed: Notify the caller
---
# {title}

{text}
'''
MEMBER_ROLE = 'probe655.engineer'
ALLOWED = ['mcp__graphtraj__tasks', 'Write(answer.txt)', 'Edit(answer.txt)']


def records(path: Path) -> list[dict]:
    """Complete JSON object lines of a file; others are skipped."""
    found = []
    try:
        text = Path(path).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return found
    for line in text.splitlines():
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            found.append(value)
    return found


def yaml_load(path: Path) -> dict:
    import yaml

    try:
        value = yaml.safe_load(Path(path).read_text(encoding='utf-8'))
    except (OSError, yaml.YAMLError):
        return {}
    return value if isinstance(value, dict) else {}


# ------------------------------------------------------------------ preflight and preparation

def parents(project: Path) -> int:
    names = ('.mcp.json', 'CLAUDE.md', 'CLAUDE.local.md', 'AGENTS.md', '.claude')
    found = [str(directory / name) for directory in Path(project).resolve().parents for name in names
             if (directory / name).exists()]
    for item in found:
        print('ancestor file:', item)
    print(f'ancestors of {Path(project).resolve()}: {"NONE hold" if not found else "HOLD"} '
          f'{", ".join(names)}')
    return 1 if found else 0


def init(stream: Path) -> int:
    rc = 1
    for record in records(stream):
        if record.get('type') == 'system' and record.get('subtype') == 'init':
            print('init: model', record.get('model'), '| apiKeySource', record.get('apiKeySource'),
                  '| claude_code_version', record.get('claude_code_version'))
        if record.get('type') == 'result':
            print('answer:', str(record.get('result'))[:200], '| is_error', record.get('is_error'))
            rc = 1 if record.get('is_error') else 0
    return rc


def prepare(project: Path, python: str) -> int:
    """Register the probe Tasks through the public CLI; roles and pre-allowed tools for the isolated project."""
    import yaml

    project = Path(project).resolve()
    graphtraj = str(Path(python).parent / 'graphtraj')
    work = project / '.graphtraj' / 'probe-655'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'evidence.md').write_text('655 probe.\n')
    rc = 0
    for task_id, (name, status, text) in TASKS.items():
        register, state = work / f'register-{task_id}.yml', work / f'state-{task_id}.yml'
        register.write_text(yaml.safe_dump({
            'task_id': task_id, 'task_name': name, 'source': f'local:scratch/655-{task_id}', 'title': name,
            'body': BODY.format(title=name, text=text), 'dependencies': [], 'schema_version': 2,
            'parent_id': None, 'disposition': 'active', 'replaced_by': [], 'retirement_reason': None}))
        state.write_text(yaml.safe_dump({
            'task_id': task_id, 'status': status, 'active_team_ordinal': None, 'worktree': None, 'branch': None,
            'current_candidate': None, 'caused_by_event_ids': [], 'evidence_refs': ['.graphtraj/probe-655/evidence.md']}))
        for argv in ((graphtraj, 'task', 'register', '--task-file', str(register)),
                     (graphtraj, 'task', 'update', '--state-file', str(state))):
            done = subprocess.run(argv, cwd=project, capture_output=True, text=True)
            print(f'{" ".join(argv[1:3])} {task_id}: exit {done.returncode} {(done.stdout + done.stderr).strip()[-160:]}')
            rc |= done.returncode
    from graphtraj.configuration.project_roles import roles_file

    roles_file(project).write_text(yaml.safe_dump({'roles': {'probe655': {'engineer': {
        'runtime': 'claude', 'model': 'claude-opus-5-5', 'reasoning_effort': 'low', 'reports': ['engineer.md']}}},
        'role_tree': {MEMBER_ROLE: {}}}, sort_keys=False))
    settings = project / '.claude' / 'settings.local.json'
    document = json.loads(settings.read_text()) if settings.exists() else {}
    permissions = document.setdefault('permissions', {})
    permissions['allow'] = sorted({*permissions.get('allow', []), *ALLOWED})
    # Approve the project's own MCP entry here, so the trust step raises only the folder-trust dialog.
    document['enabledMcpjsonServers'] = sorted({*document.get('enabledMcpjsonServers', []), 'graphtraj'})
    settings.write_text(json.dumps(document, indent=2) + '\n')
    print(f'{settings}: permissions.allow {permissions["allow"]} | enabledMcpjsonServers {document["enabledMcpjsonServers"]}')
    graph = subprocess.run((graphtraj, 'task', 'graph', '--view', 'full'), cwd=project, capture_output=True, text=True)
    shown = {task['task_id']: task.get('status') for task in (yaml.safe_load(graph.stdout) or {}).get('tasks', [])} \
        if graph.returncode == 0 else {}
    print(f'public task_graph: {shown}')
    expected = {task_id: status for task_id, (_, status, _) in TASKS.items()}
    if shown != expected:
        print(f'expected {expected}')
        rc = 1
    return rc


# ------------------------------------------------------------------ F: the facts probe

def probe_main(claude: str, probe: Path, out: Path) -> int:
    """A real claude -p Main in the probe project; a second message is sent while its Stop hook runs."""
    out.mkdir(parents=True, exist_ok=True)
    argv = [claude, '-p', '--verbose', '--input-format', 'stream-json', '--output-format', 'stream-json']
    process = subprocess.Popen(argv, cwd=probe, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=open(out / 'main-stderr.txt', 'w'), text=True)
    lines: list[str] = []

    def read() -> None:
        for line in process.stdout:
            lines.append(line)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()

    def send(text: str) -> None:
        process.stdin.write(json.dumps({'type': 'user', 'message': {'role': 'user', 'content': text}}) + '\n')
        process.stdin.flush()

    send('Reply with exactly one line: MAIN-OK. Use no tool.')
    deadline = time.time() + 240
    while time.time() < deadline and not (out / 'in-hook').exists():
        time.sleep(0.2)
    if (out / 'in-hook').exists():
        send('Reply with exactly one line: SECOND-OK. Use no tool.')
        (out / 'second-sent').write_text(str(time.time()))
    while time.time() < deadline + 300:
        if sum('"type": "result"' in line or '"type":"result"' in line for line in lines) >= 2:
            break
        if process.poll() is not None:
            break
        time.sleep(0.5)
    process.stdin.close()
    try:
        process.wait(60)
    except subprocess.TimeoutExpired:
        process.kill()
    reader.join(5)
    (out / 'main-stream.jsonl').write_text(''.join(lines))
    print(f'probe Main exit {process.returncode}; {len(lines)} stream lines in {out / "main-stream.jsonl"}')
    return 0


def probe_hook(out: Path) -> None:
    """The probe's Stop hook: fork the live Main from inside it, watch its transcript, outlast 60 s."""
    started = time.time()
    event = json.loads(sys.stdin.read())
    out.mkdir(parents=True, exist_ok=True)
    count = len(list(out.glob('hook-*.json')))
    note = {'n': count, 'fields': sorted(event), 'session_id': event.get('session_id'),
            'stop_hook_active': event.get('stop_hook_active'), 'fork_env': os.environ.get('PROBE655_FORK'),
            'started': started}
    if os.environ.get('PROBE655_FORK') or (out / 'in-hook').exists():
        # The fork's own Stop, or a later Main turn: answer at once.
        (out / f'other-{time.time_ns()}.json').write_text(json.dumps(note))
        print('{}')
        return
    transcript = Path(event['transcript_path'])
    offset = transcript.stat().st_size
    (out / 'in-hook').write_text(str(started))
    # The installed candidate's own fork command line, from this real Stop event and Main transcript (655 r2):
    # event_context reads the turn's model, effort and permission mode; checker_argv builds the argv; the
    # environment is the product's (Main's minus NESTING) plus only the probe's marker.
    from graphtraj.runtimes.claude.finalize import NESTING, checker_argv, event_context

    claude = (out / 'claude-path').read_text().strip()
    binding = {'session': event['session_id']}
    note['event_permission_mode'] = event.get('permission_mode')
    fork_exit = None
    try:
        context = event_context(binding, event)
        argv = checker_argv(claude, binding, context)
        note.update({'argv': [Path(item).name if os.path.isabs(item) else item for item in argv],
                     'context_settings': context['settings'], 'main_model': context['model']})
        environment = {key: value for key, value in os.environ.items() if key not in NESTING}
        environment['PROBE655_FORK'] = '1'
        fork = subprocess.run(argv, input='Reply with exactly one line: FORK-OK. Use no tool.', capture_output=True,
                              text=True, cwd=event.get('cwd') or None, timeout=240, env=environment)
        fork_exit = fork.returncode
        (out / 'fork-stream.jsonl').write_text(fork.stdout)
        (out / 'fork-stderr.txt').write_text(fork.stderr)
    except Exception as error:  # Judged as F1 FAIL with this text; F2 and F3 are still observed.
        note['fork_error'] = f'{type(error).__name__}: {error}'
    seen: list[dict] = []
    while time.time() - started < 75:
        with transcript.open('rb') as stream:
            stream.seek(offset)
            tail = stream.read()
        seen = [{'type': record.get('type'), 'operation': record.get('operation'), 'isMeta': record.get('isMeta')}
                for record in (json.loads(line) for line in tail.splitlines() if line.strip().startswith(b'{'))]
        time.sleep(1)
    note.update({'fork_exit': fork_exit, 'after_offset': seen, 'elapsed': time.time() - started})
    (out / f'hook-{count}.json').write_text(json.dumps(note))
    (out / 'hook-done').write_text(str(time.time() - started))
    print(json.dumps({'systemMessage': '655 probe hook done'}))


# Every flag the candidate's checker_argv can pass (src/graphtraj/runtimes/claude/finalize.py).
CHECKER_FLAGS = ('--print', '--verbose', '--output-format', '--resume', '--fork-session', '--model', '--effort',
                 '--permission-mode')


def permission_choices(text: str) -> list[str] | None:
    """The values `--permission-mode` accepts per the help text, or None when it lists none."""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if '--permission-mode' not in line:
            continue
        block = [line]
        for following in lines[index + 1:]:
            if following.lstrip().startswith('-'):
                break
            block.append(following)
        found = re.search(r'choices:\s*([^)]*)\)', ' '.join(block))
        if found:
            return re.findall(r'"([^"]+)"', found.group(1))
        return None
    return None


def init_mode(path: Path) -> str | None:
    """The permissionMode of a stream's system/init record, or None."""
    return next((record.get('permissionMode') for record in records(path)
                 if record.get('type') == 'system' and record.get('subtype') == 'init'), None)


def help_check(out: Path, first: dict) -> bool:
    """F4: the same CLI's help lists every flag the product passes; the permission mode is judged by behaviour.

    Correction 1 (real run): help-list membership is not acceptance. Claude Code 2.1.330 lists `manual`, not
    `default`, yet accepted the native value `default`. PASS needs the fork to exit 0, its stream init
    permissionMode to equal the Main's, and both to equal the Stop event's permission_mode when it carries one.
    The help list is printed as INFO only.
    """
    path = out / 'claude-help.txt'
    text = path.read_text(encoding='utf-8', errors='replace') if path.exists() else ''
    missing = [flag for flag in CHECKER_FLAGS if not re.search(re.escape(flag) + r'(?![\w-])', text)]
    flags_ok = bool(text) and not missing
    event = first.get('event_permission_mode')
    fork, main = init_mode(out / 'fork-stream.jsonl'), init_mode(out / 'main-stream.jsonl')
    exited = first.get('fork_exit') == 0
    mode_ok = exited and fork is not None and fork == main and (not event or fork == event)
    passed = flags_ok and mode_ok
    print(f'F4 `claude --help` of the same CLI ({len(text.splitlines())} lines) lists every flag the product can pass '
          f'{list(CHECKER_FLAGS)}: {"yes" if flags_ok else "missing " + str(missing or "the help text")}; '
          f'permission mode by behaviour: fork exit {first.get("fork_exit")}, fork init {fork!r}, Main init {main!r}, '
          f'Stop event {event or "(none)"!r}: {"same" if mode_ok else "NOT the same or the fork failed"}: '
          f'{"PASS" if passed else "FAIL"}')
    choices = permission_choices(text)
    passed_mode = (first.get('context_settings') or {}).get('permission_mode')
    if choices is None:
        print(f'INFO this CLI\'s help lists no --permission-mode choices; the fork was given {passed_mode!r}')
    else:
        print(f'INFO this CLI\'s help lists --permission-mode choices {choices}; the fork was given {passed_mode!r} '
              f'({"listed" if passed_mode in choices else "not listed"}) and its init reports {fork!r}')
    return passed


def probe_judge(out: Path) -> int:
    ok = True
    first = json.loads((out / 'hook-0.json').read_text()) if (out / 'hook-0.json').exists() else {}
    fork = {record.get('type') + ':' + str(record.get('subtype')): record for record in records(out / 'fork-stream.jsonl')}
    init = fork.get('system:init', {})
    result = fork.get('result:success') or fork.get('result:None') or next(
        (record for record in records(out / 'fork-stream.jsonl') if record.get('type') == 'result'), {})
    child = init.get('session_id')
    f1 = bool(first) and first.get('fork_exit') == 0 and child and child != first.get('session_id') \
        and 'FORK-OK' in str(result.get('result')) and not result.get('is_error')
    print(f'F1 fork from inside the live Main Stop hook: Main {first.get("session_id")} -> fork {child} | '
          f'fork model {init.get("model")} (Main {first.get("main_model")}) | answer {str(result.get("result"))[:60]!r} | '
          f'exit {first.get("fork_exit")}: {"PASS" if f1 else "FAIL"}')
    print(f'  argv (the candidate\'s checker_argv from this Stop event and transcript): {first.get("argv") or "not built"}')
    print(f'  turn settings it used: {first.get("context_settings")}')
    if first.get('fork_error'):
        print('  the candidate could not build or run its fork:', first['fork_error'])
    if not f1:
        print('  fork stderr:', (out / 'fork-stderr.txt').read_text()[-400:] if (out / 'fork-stderr.txt').exists() else '-')
    ok &= bool(f1)
    seen = first.get('after_offset') or []
    accepted = [item for item in seen if item['type'] == 'user' and not item.get('isMeta')
                or item['type'] == 'queue-operation' and item.get('operation') == 'enqueue']
    second = (out / 'second-sent').exists()
    print(f'F2 input sent during the hook ({"sent" if second else "NOT sent"}) appears in the Main transcript as: '
          f'{[item["type"] + (":" + item["operation"] if item.get("operation") else "") for item in seen] or "nothing"}: '
          f'{"PASS" if second and accepted else "FAIL"}')
    ok &= bool(second and accepted)
    done = (out / 'hook-done').exists()
    elapsed = float((out / 'hook-done').read_text()) if done else 0.0
    main = records(out / 'main-stream.jsonl')
    results = [record for record in main if record.get('type') == 'result']
    f3 = done and elapsed >= 75 and len(results) >= 1
    print(f'F3 the Stop hook entry (timeout 600, statusMessage) ran {elapsed:.0f} s (> the 60 s default) and the '
          f'Main went on ({len(results)} results): {"PASS" if f3 else "FAIL"}')
    ok &= bool(f3)
    ok &= help_check(out, first)
    others = [json.loads(path.read_text()) for path in sorted(out.glob('other-*.json'))]
    own = [item for item in others if item.get('fork_env')]
    print(f'INFO the fork ran the project Stop hook for itself: {len(own)} time(s) (fields {own[0]["fields"] if own else "-"})')
    print(f'probe facts: {"PASS" if ok else "FAIL"}')
    return 0 if ok else 1


# ------------------------------------------------------------------ observation

def runner_of(project: Path) -> Path:
    from graphtraj.workspace.runner_project import discover_runner_directory

    return Path(discover_runner_directory(Path(project).resolve()))


def state(project: Path) -> dict:
    """Every Claude Main binding, check, skip and Stop event, from the Runner records only."""
    runner = runner_of(project)
    bindings, checks, events = [], [], []
    for binding in sorted((runner / 'main-sessions').glob('finalize_*/session.yml')):
        saved = yaml_load(binding)
        if saved.get('runtime') != 'claude':
            continue
        bindings.append({'session': saved.get('session'), 'user_pause': saved.get('user_pause'),
                         'transcript': (saved.get('activity') or {}).get('trace_file')})
        for item in records(binding.parent / 'stop-events.jsonl'):
            events.append(item)
        for directory in sorted(binding.parent.glob('checks/*')):
            session = yaml_load(directory / 'session.yml')
            execution = yaml_load(directory / 'execution.yml')
            try:
                verdict = json.loads(execution.get('output') or 'null')
            except ValueError:
                verdict = None
            checks.append({'key': directory.name, 'created': (directory / 'session.yml').stat().st_mtime,
                           'session': session.get('session'), 'parent': session.get('parent'),
                           'ended': bool(execution), 'outcome': execution.get('outcome'),
                           'status': verdict.get('status') if isinstance(verdict, dict) else None,
                           'error': execution.get('error'), 'model': execution.get('model'),
                           'checker_models': execution.get('checker_models'), 'effort': execution.get('effort'),
                           'provider': execution.get('provider'), 'permission_mode': execution.get('permission_mode'),
                           'cancellation': execution.get('cancellation'), 'usage': execution.get('usage'),
                           'response_usage': execution.get('response_usage')})
    checks.sort(key=lambda check: check['created'])
    skips = records(runner / 'main-sessions' / 'claude-stop-skips.jsonl')
    return {'bindings': bindings, 'checks': checks, 'skips': skips, 'events': events, 'at': time.time()}


def mark(project: Path, file: Path) -> int:
    snapshot = state(project)
    Path(file).write_text(json.dumps(snapshot))
    print(f'mark: {len(snapshot["checks"])} checks, {len(snapshot["skips"])} skips, {len(snapshot["events"])} '
          f'Main Stop events, bindings {[b["session"] for b in snapshot["bindings"]]}')
    return 0


def since(project: Path, file: Path) -> tuple[dict, dict]:
    before = json.loads(Path(file).read_text())
    now = state(project)
    keys = {check['key'] for check in before['checks']}
    return before, {'checks': [check for check in now['checks'] if check['key'] not in keys],
                    'skips': now['skips'][len(before['skips']):], 'events': now['events'][len(before['events']):],
                    'bindings': now['bindings']}


def wait(project: Path, file: Path, what: str, seconds: float) -> int:
    deadline = time.time() + seconds
    last, quiet_from = None, time.time()
    while time.time() < deadline:
        _, new = since(project, file)
        signature = (len(new['checks']), sum(check['ended'] for check in new['checks']), len(new['events']), len(new['skips']))
        if signature != last:
            last, quiet_from = signature, time.time()
            print(f'{time.strftime("%H:%M:%S")} new since the mark: Main Stops {signature[2]}, checker launches '
                  f'{signature[0]} (ended {signature[1]}), skips {signature[3]}', flush=True)
        kind, _, value = what.partition(':')
        if kind == 'check' and new['checks'] and all(check['ended'] for check in new['checks']) \
                and time.time() - quiet_from >= 20:
            return 0
        if kind == 'stops' and len(new['events']) >= int(value) and all(check['ended'] for check in new['checks']) \
                and time.time() - quiet_from >= 20:
            return 0
        if kind == 'quiet' and new['events'] and time.time() - quiet_from >= float(value) \
                and all(check['ended'] for check in new['checks']):
            return 0
        time.sleep(2)
    print(f'wait: deadline of {seconds:.0f} s reached ({what})')
    return 2


def describe(check: dict) -> str:
    usage = check.get('usage') or {}
    return (f'checker {check["session"]} | outcome {check["outcome"]} | status {check["status"]} | Main model '
            f'{check["model"]} | checker models {check["checker_models"]} | effort {check["effort"]} | provider '
            f'{check["provider"]} | permission {check["permission_mode"]} | requests {usage.get("model_requests")} '
            f'| input {usage.get("input_tokens")} cached {usage.get("cached_input_tokens")} | '
            f'{("cancellation " + json.dumps(check["cancellation"])) if check.get("cancellation") else ""}'
            f'{("error " + str(check["error"])[:200]) if check.get("error") else ""}')


def native_responses(project: Path, check: dict) -> list[dict]:
    """The checker's own responses from its native transcript (beside the Main's), without inherited ones."""
    runner_state = state(project)
    transcript = next((Path(b['transcript']) for b in runner_state['bindings'] if b['session'] == check['parent']
                       and b['transcript']), None)
    if transcript is None:
        return []
    inherited = {(record.get('message') or {}).get('id') for record in records(transcript)}
    child = transcript.parent / f'{check["session"]}.jsonl'
    return [record for record in records(child)
            if record.get('type') == 'assistant' and (record.get('message') or {}).get('id') not in inherited
            and (record.get('message') or {}).get('model') not in (None, '<synthetic>')]


def native_models(project: Path, check: dict) -> list[str]:
    """The checker's own models from its native transcript."""
    return sorted({record['message']['model'] for record in native_responses(project, check)})


def native_efforts(project: Path, check: dict) -> list[str] | None:
    """The checker's own efforts from its native transcript; None when any response records none (unknown)."""
    efforts = [record.get('effort') for record in native_responses(project, check)]
    if not efforts or any(not isinstance(effort, str) or not effort for effort in efforts):
        return None
    return sorted(set(efforts))


def effort_line(project: Path, check: dict) -> tuple[bool | None, str]:
    """Compare the Main turn's effort with the checker's native one: True same, False differ, None unknown."""
    main, native = check.get('effort'), native_efforts(project, check)
    text = f'Main turn effort {main or "unknown"} | checker native effort {native or "unknown"}'
    if not main or native is None:
        return None, text
    return native == [main], text


def transcript_after(project: Path, session: str, after: float) -> list[dict]:
    """Main transcript user/assistant records written after a time (from their own timestamps)."""
    from datetime import datetime

    runner_state = state(project)
    transcript = next((Path(b['transcript']) for b in runner_state['bindings'] if b['session'] == session
                       and b['transcript']), None)
    found = []
    for record in records(transcript) if transcript else []:
        stamp = record.get('timestamp')
        try:
            moment = datetime.fromisoformat(str(stamp).replace('Z', '+00:00')).timestamp()
        except ValueError:
            continue
        if record.get('type') in ('user', 'assistant') and moment > after:
            found.append(record)
    return found


def report(project: Path, file: Path) -> int:
    _, new = since(project, file)
    print(f'since the mark: {len(new["events"])} Main Stop events, {len(new["checks"])} checker launches, '
          f'{len(new["skips"])} skipped Stops')
    for event in new['events']:
        print(f'  Main Stop: session {event.get("session_id")} stop_hook_active {event.get("stop_hook_active")} '
              f'permission {event.get("permission_mode")}')
    for check in new['checks']:
        print('  ' + describe(check))
        print(f'    checker native transcript models: {native_models(project, check) or "none read"} | '
              f'{effort_line(project, check)[1]}')
    for skip in new['skips']:
        print(f'  skipped Stop: session {skip.get("session")} | {skip.get("reason")}')
    return 0


def judge(step: str, project: Path, file: Path) -> int:
    before, new = since(project, file)
    report(project, file)
    checks, skips, events = new['checks'], new['skips'], new['events']
    results: list[tuple[bool, str]] = []

    def need(condition: bool, text: str) -> None:
        results.append((bool(condition), text))
        print(f'{"PASS" if condition else "FAIL"}: {text}')

    def same_model(check: dict) -> None:
        native = native_models(project, check)
        need(check['checker_models'] and set(check['checker_models']) == {check['model']}
             and native and set(native) == {check['model']},
             f'checker model equals the Main turn model {check["model"]} (stream {check["checker_models"]}, '
             f'native transcript {native})')
        same, text = effort_line(project, check)
        if same is None:
            print(f'INFO checker effort vs Main turn effort: unknown ({text})')
        else:
            need(same, f'checker effort equals the Main turn effort ({text})')

    def own_stop_skipped(launched: list[dict]) -> None:
        children = {check['session'] for check in launched}
        own = [skip for skip in skips if skip.get('session') in children]
        print(f'INFO the checker forks ran this project Stop hook for themselves {len(own)} time(s); '
              f'each skipped before any paid work: {[skip.get("reason") for skip in own]}')
        need(not any(check['parent'] in children for check in checks),
             'no checker launch belongs to a checker fork (no recursion)')

    completed = [check for check in checks if check['outcome'] == 'completed']
    if step == 'A':
        need(len(events) >= 1, f'a Main Stop reached the hook ({len(events)})')
        need(len(checks) == 1, f'exactly one checker launch for that Stop ({len(checks)})')
        need(len(completed) == 1 and completed[0]['status'] in ('completed', 'waiting'),
             f'its verdict is completed or waiting ({[c["status"] for c in checks]})')
        if completed:
            same_model(completed[0])
            own_stop_skipped(checks)
            after = transcript_after(project, completed[0]['parent'], completed[0]['created'])
            woke = [record for record in after if record['type'] == 'assistant']
            need(not woke, f'the Main was not woken: no Main response after the check started ({len(woke)})')
    elif step == 'D':
        need(not checks, f'the same boundary delivered twice started no checker ({len(checks)} launches)')
    elif step == 'B':
        actionable = [check for check in completed if check['status'] == 'actionable']
        need(actionable, f'an actionable verdict ({[c["status"] for c in checks]})')
        if actionable:
            same_model(actionable[0])
            after = transcript_after(project, actionable[0]['parent'], actionable[0]['created'])
            work = [record for record in after if record['type'] == 'assistant']
            need(work, f'the same Main continued after it ({len(work)} Main responses in session {actionable[0]["parent"]})')
            need(any(event.get('stop_hook_active') for event in events),
                 'Claude Code marked the continued turn\'s Stop stop_hook_active')
        own_stop_skipped(checks)
    elif step == 'P':
        bindings = {b['session']: b for b in new['bindings']}
        paused = [b for b in bindings.values() if (b.get('user_pause') or {}).get('revision', 0) >= 2]
        need(paused, f'the Main recorded pause and resume through bind_main_finalize ({[b.get("user_pause") for b in bindings.values()]})')
        need(len(events) >= 3, f'at least three Main Stops (pause, explanation, resume): {len(events)}')
        need(len(checks) == 1, f'exactly one checker launch: the one after the resume ({len(checks)})')
    elif step == 'S':
        cancelled = [check for check in checks if check['outcome'] == 'cancelled']
        need(cancelled and (cancelled[0].get('cancellation') or {}).get('record') in ('queue-operation', 'user'),
             f'the check running when input arrived was cancelled by that native record '
             f'({[c.get("cancellation") for c in cancelled]})')
        need(completed, f'the next Stop checked normally ({[c["status"] for c in completed]})')
    elif step == 'N':
        need(len(events) >= 1, f'the Main Stop reached the hook ({len(events)})')
        need(len(checks) == 1 and checks[0]['parent'] in {e.get('session_id') for e in events},
             f'one checker launch, for the Main Stop only ({len(checks)})')
        need(all(skip.get('session') in {c['session'] for c in checks} for skip in skips),
             f'no subagent Stop reached the hook ({[s.get("reason") for s in skips]})')
    elif step == 'M':
        members = {yaml_load(path).get('session') for path in (runner_of(project) / 'sessions').glob('*/session.yml')}
        members.discard(None)
        need(members, f'a GraphTraj member Session ran ({sorted(members)})')
        need(not any(check['session'] in members or check['parent'] in members for check in checks),
             f'no checker launch belongs to a member ({len(checks)} launches since the mark, parents '
             f'{sorted({c["parent"] for c in checks})})')
        print(f'INFO member Stops the hook skipped: {[s for s in skips if s.get("session") in members]}')
    elif step == 'E':
        need(not checks, f'the empty task graph started no checker ({len(checks)})')
        need(len(events) >= 1, f'the Main Stop reached the hook ({len(events)})')
    else:
        print(f'unknown step {step}')
        return 2
    ok = all(condition for condition, _ in results)
    if step == 'B' and not ok:
        print('B FAILED: the record-shape diagnosis of the Main transcript around its last Stop (as step Bx):')
        bx(project)
    print(f'RESULT 655 {step}: {"PASS" if ok else "FAIL"}')
    return 0 if ok else 1


def replay(project: Path) -> int:
    """Deliver the last recorded Main Stop event twice at once through the configured hook command."""
    runner_state = state(project)
    if not runner_state['events']:
        print('no recorded Main Stop event')
        return 1
    event = {key: value for key, value in runner_state['events'][-1].items() if key not in ('received_at', 'pid')}
    settings = json.loads((Path(project) / '.claude' / 'settings.local.json').read_text())
    command = next(hook['command'] for entry in settings['hooks']['Stop'] for hook in entry['hooks']
                   if 'graphtraj.runtimes.claude.stop_hook' in hook['command'])
    print(f'replaying the Main Stop of session {event.get("session_id")} twice at once through: {command}')
    processes = [subprocess.Popen(command, shell=True, cwd=project, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True) for _ in range(2)]
    for process in processes:
        process.stdin.write(json.dumps(event))
        process.stdin.close()
    for index, process in enumerate(processes):
        output = process.stdout.read().strip()
        print(f'delivery {index + 1}: exit {process.wait(600)} | output {output[:300] or "(none)"}')
    return 0


def bx(project: Path, session: str | None = None) -> int:
    """Correction 2: the bound Main transcript's record shapes around the last Stop, read only, no message text.

    Prints every record from the second-to-last real prompt (finalize._prompt) to the end, the Stop events, the
    record current_turn takes as the turn start now, and whether the turn's response exists and is later than
    that Stop's received_at.
    """
    from datetime import datetime
    from graphtraj.runtimes.claude import finalize

    current = state(project)
    events = [e for e in current['events'] if session in (None, e.get('session_id'))]
    if not events:
        print('Bx: no recorded Main Stop event')
        return 1
    last = events[-1]
    session = last.get('session_id')
    transcript = Path(last.get('transcript_path') or '')
    print(f'Bx: Main Session {session}; transcript {Path(transcript).name} '
          f'({transcript.stat().st_size if transcript.is_file() else "MISSING"} bytes now)')
    print('Stop events of this Session (received_at, stop_hook_active, permission_mode):')
    for event in events:
        if event.get('session_id') == session:
            print(f'  {event.get("received_at"):.3f} '
                  f'({datetime.fromtimestamp(event["received_at"]).astimezone().isoformat(timespec="milliseconds")}) '
                  f'active {event.get("stop_hook_active")} mode {event.get("permission_mode")}')
    if not transcript.is_file():
        return 1
    all_records = records(transcript)
    prompts = [index for index, record in enumerate(all_records) if finalize._prompt(record)]
    begin = prompts[-2] if len(prompts) >= 2 else 0

    def stamp(record: dict) -> float | None:
        try:
            return datetime.fromisoformat(str(record.get('timestamp')).replace('Z', '+00:00')).timestamp()
        except ValueError:
            return None

    def parts(record: dict) -> str:
        message = record.get('message')
        content = message.get('content') if isinstance(message, dict) else None
        if isinstance(content, str):
            return 'str'
        if isinstance(content, list):
            return ','.join(str(part.get('type')) if isinstance(part, dict) else type(part).__name__ for part in content)
        return '-'

    print(f'records {begin}..{len(all_records) - 1} of {len(all_records)} (from the second-to-last real prompt):')
    for index in range(begin, len(all_records)):
        record = all_records[index]
        message = record.get('message') if isinstance(record.get('message'), dict) else {}
        prefix = ''
        if record.get('type') == 'user':
            text = finalize._text(record)
            prefix = f' text[:40]={text[:40]!r}' if text is not None else ' text=<tool_result>'
        print(f'  [{index}] {record.get("type")}/{record.get("subtype") or record.get("operation") or "-"} '
              f'isMeta={record.get("isMeta")} isSidechain={record.get("isSidechain")} promptId={record.get("promptId")} '
              f'uuid={record.get("uuid")} parent={record.get("parentUuid")} ts={record.get("timestamp")} '
              f'model={message.get("model")} parts={parts(record)} _prompt={finalize._prompt(record)}'
              f'{" attachment=" + str((record.get("attachment") or {}).get("type")) if record.get("type") == "attachment" else ""}'
              f'{prefix}')
    start = prompts[-1] if prompts else -1
    print(f'current_turn would take record [{start}] as the turn start now')
    responses = [index for index in range(start + 1, len(all_records)) if all_records[index].get('type') == 'assistant'
                 and (all_records[index].get('message') or {}).get('model') not in (None, '<synthetic>')]
    print(f'non-synthetic assistant records after it now: {responses}')
    try:
        finalize.current_turn(transcript, session)
        print('current_turn now: OK')
    except ValueError as error:
        print(f'current_turn now: ValueError: {error}')
    received = last.get('received_at')
    later = []
    for index, record in enumerate(all_records):
        message = record.get('message') if isinstance(record.get('message'), dict) else {}
        texts = [part.get('text', '') for part in message.get('content') or [] if isinstance(part, dict)
                 and part.get('type') == 'text'] if isinstance(message.get('content'), list) else []
        if record.get('type') == 'assistant' and any(text.strip().startswith('starting') for text in texts):
            moment = stamp(record)
            later.append(index)
            print(f'the "starting" response: record [{index}] ts {record.get("timestamp")} ({moment}) vs the last Stop '
                  f'received_at {received:.3f}: {"LATER than the Stop" if moment and moment > received else "before the Stop"}')
    if not later:
        print('the "starting" response: NOT in the transcript now')
    return 0


PRODUCERS = ('probe_hook', 'probe_main')


def producers_unchanged(old: Path) -> int:
    """Fj: the code that produced the retained probe records equals this file's (functions compared as source)."""
    import ast

    def sources(text: str) -> dict:
        tree = ast.parse(text)
        return {node.name: ast.get_source_segment(text, node) for node in tree.body
                if isinstance(node, ast.FunctionDef) and node.name in PRODUCERS}

    before, now = sources(Path(old).read_text()), sources(Path(__file__).read_text())
    same = all(before.get(name) is not None and before.get(name) == now.get(name) for name in PRODUCERS)
    print(f'record producers {list(PRODUCERS)} in x655.py: {"unchanged" if same else "CHANGED"} since the run that made them')
    return 0 if same else 1


def main(argv: list[str]) -> int:
    command = argv[0] if argv else ''
    if command == 'bx':
        return bx(Path(argv[1]), argv[2] if len(argv) > 2 else None)
    if command == 'producers-unchanged':
        return producers_unchanged(Path(argv[1]))
    if command == 'parents':
        return parents(Path(argv[1]))
    if command == 'init':
        return init(Path(argv[1]))
    if command == 'prepare':
        return prepare(Path(argv[1]), argv[2])
    if command == 'probe-main':
        return probe_main(argv[1], Path(argv[2]), Path(argv[3]))
    if command == 'probe-hook':
        probe_hook(Path(argv[1]))
        return 0
    if command == 'probe-judge':
        return probe_judge(Path(argv[1]))
    if command == 'mark':
        return mark(Path(argv[1]), Path(argv[2]))
    if command == 'wait':
        return wait(Path(argv[1]), Path(argv[2]), argv[3], float(argv[4]))
    if command == 'report':
        return report(Path(argv[1]), Path(argv[2]))
    if command == 'judge':
        return judge(argv[1], Path(argv[2]), Path(argv[3]))
    if command == 'replay':
        return replay(Path(argv[1]))
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
