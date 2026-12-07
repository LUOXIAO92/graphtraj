"""Task 697 judge for one host's user session (python -I judge697.py <host> <project> <evidence> <quiet> <nonce> <since>).

Reads only records: the project's Main binding (main-sessions/finalize_*/session.yml), its checker records
(checks/*/session.yml, execution.yml), quiet.jsonl (Codex, Claude Code, Antigravity), the probe file, the recording
proxy's starts.jsonl, and the times of the user's marker prompts in the host's own Session file. A Session file is
read only when it was modified after <since> and contains this run's <nonce>; only times are printed, never text.

Prints CHECK/FACT lines and RESULT <host> PASS|FAIL|WAIT. WAIT means the session is still inside a window that must
be over before a criterion can be decided (nothing is judged then).
"""
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import yaml

from graphtraj.execution.main_finalize import parse_check_result

host, project, evidence, quiet, nonce, since = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), float(sys.argv[4]), sys.argv[5], float(sys.argv[6])
RUNTIME = {'codex': 'codex', 'claude': 'claude', 'agy': 'antigravity', 'dsh': 'dsh', 'pi': 'pi'}[host]
PY_HOSTS = {'codex', 'claude', 'agy'}
SLACK = 2.0
NOW = time.time()
ok, wait = True, False


def check(name, passed, detail=''):
    global ok
    ok = ok and bool(passed)
    print(f"CHECK 697 {host} {name}: {'PASS' if passed else 'FAIL'}{f' ({detail})' if detail else ''}")


def fact(text):
    print(f'FACT 697 {host} {text}')


def rel(t):
    return 'none' if t is None else f'{t - since:+.1f}s'


# --- Main binding and checkers -------------------------------------------------------------------------------
bindings = []
for runner in (project / '.graphtraj' / 'runner', project / '.graphtraj' / 'core' / 'runner'):
    for path in sorted(runner.glob('main-sessions/finalize_*/session.yml')):
        try:
            document = yaml.safe_load(path.read_text(encoding='utf-8')) or {}
        except (OSError, yaml.YAMLError):
            continue
        if document.get('runtime') == RUNTIME:
            bindings.append((path, document))
fact(f'Main bindings for runtime {RUNTIME}: {len(bindings)}')
check('binding', len(bindings) == 1, 'exactly one Main binding (one Main Session in this run)')
if len(bindings) != 1:
    print(f'RESULT {host} FAIL')
    sys.exit(1)
binding_file, binding = bindings[0]
directory = binding_file.parent


def born(path):
    stat = path.stat()
    return getattr(stat, 'st_birthtime', stat.st_mtime)


checks = []
for session in sorted(directory.glob('checks/*/session.yml')):
    execution = session.parent / 'execution.yml'
    status, ended = None, None
    if execution.is_file():
        ended = execution.stat().st_mtime
        try:
            native = yaml.safe_load(execution.read_text(encoding='utf-8')) or {}
            status = parse_check_result(native.get('output', '')).get('status') if native.get('output') else native.get('outcome')
        except Exception as error:  # noqa: BLE001 - shown as the status
            status = f'unparsed ({type(error).__name__})'
    checks.append({'start': born(session.parent), 'end': ended, 'status': status})
checks.sort(key=lambda c: c['start'])
for index, c in enumerate(checks, 1):
    fact(f'checker {index}: started {rel(c["start"])}, recorded {rel(c["end"])}, status {c["status"]}')

quiet_log = []
if (directory / 'quiet.jsonl').is_file():
    for line in (directory / 'quiet.jsonl').read_text(encoding='utf-8').splitlines():
        try:
            quiet_log.append(json.loads(line))
        except ValueError:
            pass
for entry in quiet_log:
    fact('quiet.jsonl ' + ' '.join(f'{k}={entry[k] if k != "at" and k != "due_at" else rel(entry[k])}'
                                    for k in ('at', 'outcome', 'status', 'delivered', 'reason', 'due_at') if k in entry))

# --- Marker times from the host's own Session file -----------------------------------------------------------
markers = {}
# Only this host's own Session folder (and the project); files are read only when newer than <since> and holding
# this run's nonce.
home = Path.home()
roots = {'codex': [home / '.codex/sessions'],
         'claude': [home / '.claude/projects' / str(project.resolve()).replace('/', '-').replace('.', '-')],
         'agy': [home / '.gemini/antigravity'],
         'dsh': [home / '.dsh', home / '.local/share/dsh'],
         'pi': [home / '.pi/agent/sessions']}[host] + [project]
files = 0


def stamp(value):
    if isinstance(value, (int, float)):
        return value / 1000 if value > 1e12 else float(value)
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()
        except ValueError:
            return None
    return None


def first_time(node):
    if isinstance(node, dict):
        for key in ('timestamp', 'time', 'ts', 'created_at', 'createdAt'):
            if key in node and (t := stamp(node[key])) is not None:
                return t
        for value in node.values():
            if isinstance(value, (dict, list)) and (t := first_time(value)) is not None:
                return t
    if isinstance(node, list):
        for value in node:
            if (t := first_time(value)) is not None:
                return t
    return None


for root in roots:
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in ('node_modules', '.git')]
        for name in names:
            path = Path(base) / name
            try:
                if path.stat().st_mtime < since or path.stat().st_size > 50_000_000 or not name.endswith(('.jsonl', '.json')):
                    continue
                text = path.read_text(encoding='utf-8', errors='replace')
            except OSError:
                continue
            if nonce not in text:
                continue
            files += 1
            for line in text.splitlines():
                if nonce not in line:
                    continue
                try:
                    t = first_time(json.loads(line))
                except ValueError:
                    continue
                if t is None or t < since:
                    continue
                for label in ('R1', 'R2', 'R3', 'R4', 'R5', 'R6', 'PAUSE', 'STILL'):
                    if f'{label}-{nonce}' in line:
                        markers[label] = min(markers.get(label, t), t)
fact(f'Session files holding this run\'s nonce: {files}; marker times: ' + (', '.join(f'{k} {rel(v)}' for k, v in sorted(markers.items(), key=lambda kv: kv[1])) or 'none found'))

resets = sorted(v for k, v in markers.items() if k.startswith('R'))
pause_at = markers.get('PAUSE')
before_pause = [c for c in checks if pause_at is None or c['start'] < pause_at]

# --- (a) non-blocking turn end and (b) reset with zero checkers -----------------------------------------------
if host in PY_HOSTS:
    armed = [e for e in quiet_log if e.get('outcome') == 'armed']
    fact(f'armed pending checks: {len(armed)}')
    quick = [b['at'] - a['at'] for a, b in zip(armed, armed[1:]) if b['at'] < a['due_at']]
    check('a-nonblocking', bool(quick), f'a later turn end armed inside the earlier window {len(quick)} time(s): the Stop returned and the next input ran before the window ended')
if len(resets) >= 2:
    gaps = [b - a for a, b in zip(resets, resets[1:])]
    fact(f'gaps between reset prompts: {", ".join(f"{g:.1f}s" for g in gaps)}; span {resets[-1] - resets[0]:.1f}s, quiet {quiet:.0f}s')
    check('a-next-input-accepted', all(g < quiet for g in gaps), 'each next prompt was accepted inside the quiet window after the previous one')
    check('b-falsifiable', resets[-1] - resets[0] > quiet, 'the reset prompts span more than one quiet window, so a timer that was not reset would have started a checker')
    early = [c for c in checks if c['start'] < resets[-1] + quiet - SLACK]
    check('b-zero-checkers-in-window', not early, f'checkers started before the last reset prompt + quiet: {len(early)}')
    if host in PY_HOSTS:
        dropped = [e for e in quiet_log if e.get('outcome') in ('replaced', 'cancelled') and e['at'] <= resets[-1] + SLACK]
        fact(f'pending checks replaced or cancelled during the reset prompts: {len(dropped)}')
else:
    check('b-reset-prompts-found', False, f'{len(resets)} reset prompt time(s) found in the host Session file')

# --- (c) actionable wakes the idle Main; completed/waiting do not -----------------------------------------------
probe = project / 'probe-697.txt'
probe_at = probe.stat().st_mtime if probe.is_file() else None
first = before_pause[0] if before_pause else None
if first is None:
    if resets and NOW < resets[-1] + quiet + 120:
        wait = True
        fact('no checker yet; the window after the last reset prompt is still running (WAIT)')
    check('c-actionable-check', False, 'no checker after the reset prompts')
else:
    check('c-first-is-actionable', first['status'] == 'actionable', f'first checker status {first["status"]}')
    if host in PY_HOSTS:
        delivered = [e for e in quiet_log if e.get('outcome') == 'checked' and e.get('status') == 'actionable' and e.get('delivered')]
        check('c-actionable-delivered', bool(delivered), 'quiet.jsonl: checked actionable delivered=true')
    late_user = [k for k, v in markers.items() if k.startswith('R') and first['start'] < v < (probe_at or NOW)]
    check('c-main-woke', probe_at is not None and probe_at > first['start'] and not late_user and 'DONE-697' in probe.read_text(errors='replace'),
          f'probe-697.txt written {rel(probe_at)} after the actionable check {rel(first["start"])}, with no user prompt in between ({late_user or "none"})')
    later = [c for c in before_pause[1:] if c['status'] in ('completed', 'waiting')]
    if not later:
        wait = wait or (probe_at is not None and NOW < probe_at + quiet + 180)
        check('c-completed-or-waiting', False, 'no completed or waiting checker after the woken turn')
    else:
        done = later[0]
        done_at = done['end'] or done['start']
        after = [c for c in before_pause if c['start'] > done_at]
        if NOW < done_at + 2 * quiet and pause_at is None:
            wait = True
            fact(f'the completed/waiting record is only {NOW - done_at:.0f}s old; at least {2 * quiet:.0f}s are needed (WAIT)')
        idle_until = pause_at or NOW
        check('c-not-woken', not after and (probe_at or 0) < done_at and idle_until - done_at >= 2 * quiet,
              f'{done["status"]} at {rel(done_at)}; later checkers {len(after)}; probe untouched since; idle for {idle_until - done_at:.0f}s')
        if host in PY_HOSTS:
            rearmed = [e for e in quiet_log if e.get('outcome') == 'armed' and e['at'] > done_at and (pause_at is None or e['at'] < pause_at)]
            check('c-no-new-turn', not rearmed, f'no Stop armed again after {done["status"]}: {len(rearmed)}')

# --- DSH: the Main's own pause --------------------------------------------------------------------------------
if host == 'dsh':
    paused = (binding.get('user_pause') or {}).get('paused')
    check('pause-recorded', paused is True, f'binding user_pause.paused = {paused}')
    still = markers.get('STILL')
    if pause_at is None or still is None:
        check('pause-turns', False, f'PAUSE {rel(pause_at)}, STILL {rel(still)}')
    else:
        after_pause = [c for c in checks if c['start'] > pause_at]
        if NOW < still + 2 * quiet:
            wait = True
        check('pause-zero-checkers', not after_pause and NOW >= still + 2 * quiet,
              f'checkers after the pause: {len(after_pause)}; {NOW - still:.0f}s since STILL (needs {2 * quiet:.0f}s)')

# --- Recording proxy ------------------------------------------------------------------------------------------
starts = []
log = evidence / 'starts.jsonl'
if log.is_file():
    starts = [json.loads(line) for line in log.read_text(encoding='utf-8').splitlines() if line.strip()]
starts = [s for s in starts if s['at'] >= since]
fact(f'proxy starts since launch: {len(starts)} (' + ', '.join(f'{s["program"]} {s.get("first") or ""} checker={s["checker"]} {rel(s["at"])}'.replace('  ', ' ') for s in starts[:12]) + ')')
early_proxy = [s for s in starts[1:] if resets and s['at'] < resets[-1] + quiet - SLACK and s['checker']]
check('b-zero-checker-processes-in-window', not early_proxy, f'checker-marked process starts through the proxy inside the reset window: {len(early_proxy)}')

print(f"RESULT {host} {'WAIT' if wait and not ok else 'PASS' if ok else 'FAIL'}")
sys.exit(0 if ok else 1)
