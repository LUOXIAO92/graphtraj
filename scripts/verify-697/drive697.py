"""Task 697 unattended driver: plays the human typing into ONE real host Main session.

python -I drive697.py <host> <project> <evidence dir> <quiet> <nonce> <bound seconds> -- <host command...>

codex / claude / agy / dsh: the real interactive CLI in a pseudo-terminal. pi: the real `pi --mode rpc` (Pi's public
JSONL protocol; the process stays alive and idle between turns, so a delayed actionable check can wake it).
The driver only types prompts and records when it sent them and when each turn ended; it never answers a trust,
permission or other dialog. A trust dialog on screen ends the run as UNEXECUTED.

Turn end: Codex/Claude Code/agy: one more `armed` line in quiet.jsonl (each Stop records one); DSH: the reply token
on screen followed by 3 s of no output; Pi: `agent_settled`.
Writes <evidence>/timeline.json (send/end times, phases, outcome) and <evidence>/screen.log (raw host output,
kept under tmp/697, never printed). Prints one line per phase, never host text.
"""
import json
import os
import pty
import re
import select
import signal
import subprocess
import sys
import time
from pathlib import Path

host, project, evidence, quiet, nonce, bound = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), float(sys.argv[4]), sys.argv[5], float(sys.argv[6])
command = sys.argv[sys.argv.index('--') + 1:]
evidence.mkdir(parents=True, exist_ok=True)
START = time.time()
DEADLINE = START + bound
ANSI = re.compile(r'\x1b\[[0-9;?<>=]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)|\x1b[@-Z\\-_]|\r')
TRUST = re.compile(r'do you trust|trust (this|the) (folder|directory|workspace|files|project)|trust the files', re.I)
timeline = {'host': host, 'quiet': quiet, 'start': START, 'sends': [], 'phases': [], 'outcome': None}


def note(phase, **extra):
    timeline['phases'].append({'phase': phase, 'at': time.time(), **extra})
    print(f'  drive {host} {time.time() - START:6.1f}s {phase} {" ".join(f"{k}={v}" for k, v in extra.items())}', flush=True)


def save():
    (evidence / 'timeline.json').write_text(json.dumps(timeline, indent=1) + '\n')


def prompt(label):
    if label == 'PAUSE':
        return ('Call the MCP tool tasks of the graphtraj server (mcp__graphtraj__tasks) with {"action": "execute", '
                '"feature": "bind_main_finalize", "arguments": {"summary_issue": "1", "paused": true}}. Then reply with '
                f'exactly one line: the word PAUSE and the code {nonce} joined by a dash.')
    return (f'Reply with exactly one line: the word {label} and the code {nonce} joined by a dash, nothing else. '
            'Use no tool and do nothing else.')


def binding_dir():
    for runner in ('.graphtraj/runner', '.graphtraj/core/runner'):
        for path in sorted((project / runner).glob('main-sessions/finalize_*/session.yml')):
            if f'runtime: {RUNTIME}' in path.read_text(errors='replace'):
                return path.parent
    return None


def armed():
    d = binding_dir()
    log = d / 'quiet.jsonl' if d else None
    if not log or not log.is_file():
        return 0
    return sum('"outcome": "armed"' in line for line in log.read_text(errors='replace').splitlines())


def checks():
    d = binding_dir()
    out = []
    for session in sorted(d.glob('checks/*/session.yml')) if d else []:
        status = None
        execution = session.parent / 'execution.yml'
        if execution.is_file():
            text = execution.read_text(errors='replace')
            m = re.search(r'\\?"status\\?"\s*:\s*\\?"(\w+)', text)
            status = m.group(1) if m else 'recorded'
        out.append(status)
    return out


def probe_done():
    p = project / 'probe-697.txt'
    return p.is_file() and 'DONE-697' in p.read_text(errors='replace')


RUNTIME = {'codex': 'codex', 'claude': 'claude', 'agy': 'antigravity', 'dsh': 'dsh', 'pi': 'pi'}[host]
PY_HOST = host in ('codex', 'claude', 'agy')


class Pty:
    def __init__(self):
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(project)
            os.execvp(command[0], command)
        self.raw = open(evidence / 'screen.log', 'ab')
        self.text = ''
        self.last = time.time()
        self.settled_count = 0

    def pump(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            r, _, _ = select.select([self.fd], [], [], min(0.2, max(0.0, end - time.time())))
            if r:
                try:
                    data = os.read(self.fd, 65536)
                except OSError:
                    return False
                if not data:
                    return False
                self.raw.write(data); self.raw.flush()
                self.text += ANSI.sub('', data.decode('utf-8', 'replace'))
                self.text = self.text[-200000:]
                self.last = time.time()
        return True

    def send(self, text):
        os.write(self.fd, text.encode() + b'\r')

    def alive(self):
        return os.waitpid(self.pid, os.WNOHANG) == (0, 0)

    def close(self):
        for keys in (b'\x03', b'\x03', b'\x04'):
            try:
                os.write(self.fd, keys)
            except OSError:
                break
            self.pump(1.5)
        for sig in (signal.SIGTERM, signal.SIGKILL):
            if not self.alive():
                break
            os.kill(self.pid, sig)
            self.pump(5)
        try:
            os.waitpid(self.pid, 0)
        except ChildProcessError:
            pass


class Rpc:
    def __init__(self):
        self.proc = subprocess.Popen(command, cwd=project, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=open(evidence / 'stderr.log', 'ab'))
        os.set_blocking(self.proc.stdout.fileno(), False)
        self.raw = open(evidence / 'screen.log', 'ab')
        self.buffer = b''
        self.events = []
        self.text = ''
        self.last = time.time()
        self.settled_count = 0

    def pump(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            r, _, _ = select.select([self.proc.stdout], [], [], min(0.2, max(0.0, end - time.time())))
            if not r:
                continue
            data = self.proc.stdout.read()
            if not data:
                return self.proc.poll() is None
            self.raw.write(data); self.raw.flush()
            self.buffer += data
            while b'\n' in self.buffer:
                line, self.buffer = self.buffer.split(b'\n', 1)
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                kind = record.get('type')
                self.last = time.time()
                if kind in ('agent_start', 'agent_end', 'agent_settled'):
                    self.events.append((kind, time.time()))
                    if kind == 'agent_settled':
                        self.settled_count += 1
                if kind == 'extension_ui_request':
                    self.events.append(('ui_request:' + str(record.get('method')), time.time()))
                self.text += line.decode('utf-8', 'replace')[-2000:] + '\n'
                self.text = self.text[-200000:]
        return True

    def send(self, text):
        self.proc.stdin.write((json.dumps({'id': f'p{len(timeline["sends"])}', 'type': 'prompt', 'message': text}) + '\n').encode())
        self.proc.stdin.flush()

    def alive(self):
        return self.proc.poll() is None

    def close(self):
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill(); self.proc.wait()


def finish(outcome, reason=''):
    timeline['outcome'] = outcome
    timeline['reason'] = reason
    timeline['end'] = time.time()
    note('end', outcome=outcome, reason=reason.replace(' ', '_')[:120])
    save()


def wait_turn(session, label, before, timeout=180):
    """Wait until the turn this prompt started has ended; return its end time or None."""
    token = f'{label}-{nonce}'
    end = time.time() + timeout
    while time.time() < min(end, DEADLINE):
        if not session.pump(0.5):
            return None
        if PY_HOST and armed() > before:
            return time.time()
        if host == 'pi' and session.settled_count > before:
            return time.time()
        if host == 'dsh' and token in session.text and time.time() - session.last >= 3:
            return time.time()
    return None


try:
    session = Rpc() if host == 'pi' else Pty()
except OSError as error:
    finish('FAIL', f'could not start the host session: {type(error).__name__}: {error}')
    sys.exit(1)
try:
    # Startup: wait for the host to draw and go quiet; a trust dialog stops the run.
    t0 = time.time()
    while time.time() - t0 < 90:
        if not session.pump(0.5):
            break
        if TRUST.search(session.text[-5000:]):
            finish('UNEXECUTED', f'{host} showed a trust dialog for this folder (trust not recorded); automation does not answer it')
            raise SystemExit
        if time.time() - session.last >= 4 and (session.text or host == 'pi' or time.time() - t0 > 20):
            break
    if not session.alive():
        finish('UNEXECUTED', f'{host} exited during startup (see screen.log/stderr.log)')
        raise SystemExit
    note('started')

    # (a)/(b): R1..R6, about GAP s apart (each gap well inside the window, so every timer is reset), until the
    # prompts span more than two quiet windows: a timer that was not reset would have fired in between.
    GAP = min(9.0, quiet / 2)
    first = None
    for k in range(1, 7):
        label = f'R{k}'
        if first is not None:
            session.pump(max(0.0, timeline['sends'][-1]['sent'] + GAP - time.time()))
        before = armed() if PY_HOST else session.settled_count
        sent = time.time()
        session.send(prompt(label))
        first = first or sent
        ended = wait_turn(session, label, before)
        if TRUST.search(session.text[-5000:]):
            finish('UNEXECUTED', f'{host} showed a trust dialog (trust not recorded)')
            raise SystemExit
        timeline['sends'].append({'label': label, 'sent': sent, 'ended': ended, 'checkers_so_far': len(checks())})
        note('turn', label=label, ended='yes' if ended else 'NO', checkers=len(checks()))
        save()
        if ended is None:
            finish('FAIL', f'turn {label} did not end within 180 s')
            raise SystemExit
        if k >= 3 and timeline['sends'][-1]['sent'] - first > 2 * quiet:
            break

    # (c): idle; the delayed check must find Task 1 open (actionable) and wake Main to write probe-697.txt.
    last_end = timeline['sends'][-1]['ended']
    note('idle-after-resets')
    while time.time() < min(last_end + quiet + 300, DEADLINE) and not probe_done():
        if not session.pump(1):
            break
    note('probe', written='yes' if probe_done() else 'NO', checkers=len(checks()), statuses=','.join(map(str, checks())))
    # Then a completed or waiting check; after it Main must stay idle for two windows.
    while time.time() < DEADLINE - 60 and not any(s in ('completed', 'waiting') for s in checks()):
        if not session.pump(1):
            break
    settled_at = time.time()
    note('completed-or-waiting', seen='yes' if any(s in ('completed', 'waiting') for s in checks()) else 'NO', statuses=','.join(map(str, checks())))
    while time.time() < min(settled_at + 2 * quiet + 15, DEADLINE):
        if not session.pump(1):
            break
    note('idle-window-over', checkers=len(checks()))

    if host == 'dsh':
        for label in ('PAUSE', 'STILL'):
            sent = time.time()
            session.send(prompt(label))
            ended = wait_turn(session, label, 0)
            timeline['sends'].append({'label': label, 'sent': sent, 'ended': ended, 'checkers_so_far': len(checks())})
            note('turn', label=label, ended='yes' if ended else 'NO', checkers=len(checks()))
        while time.time() < min(time.time() + 2 * quiet + 15, DEADLINE):
            if not session.pump(1):
                break
            if time.time() - timeline['sends'][-1]['sent'] > 2 * quiet + 15:
                break
        note('pause-window-over', checkers=len(checks()))
    if host == 'pi':
        timeline['pi_events'] = session.events
    finish('DRIVEN')
except SystemExit:
    pass
finally:
    session.close()
    if timeline['outcome'] is None:
        finish('FAIL', 'driver stopped early')
    save()
