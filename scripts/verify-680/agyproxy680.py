"""Task 680 recording proxy for ``agy`` (run as ``python -I agyproxy680.py <real agy> <log dir> [agy arguments]``).

setup installs ``<ROOT>/bin/agy``, a two-line shell wrapper that runs this file with the real agy's
path (given at run time, never committed) and the log directory. Every start is one line of
``<log>/starts.jsonl``: time, pid, parent pid, argv, cwd, the environment's variable NAMES (never
values) and whether it is a GraphTraj completion checker (``GRAPHTRAJ_ANTIGRAVITY_FINALIZE_CHECKER``
set). For ``agy acp`` the JSON-RPC lines in both directions are copied to ``<log>/acp-<pid>.jsonl``
(the conversation stays on this machine, in the git-ignored evidence); anything else is ``exec``-ed
unchanged. The proxy changes no byte of either stream and forwards SIGINT and SIGTERM.
"""
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

CHECKER_ENV = 'GRAPHTRAJ_ANTIGRAVITY_FINALIZE_CHECKER'


def log_line(path: Path, document: dict) -> None:
    with path.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(document, ensure_ascii=False) + '\n')


def pump(source, sink, record: Path, direction: str, lock: threading.Lock) -> None:
    for line in iter(source.readline, b''):
        sink.write(line)
        sink.flush()
        try:
            message = json.loads(line)
        except ValueError:
            message = {'unparsed': line[:2000].decode('utf-8', 'replace')}
        with lock:
            log_line(record, {'at': time.time(), 'dir': direction, 'msg': message})
    try:
        sink.close()
    except OSError:
        pass


def main() -> int:
    real, logs, args = sys.argv[1], Path(sys.argv[2]), sys.argv[3:]
    logs.mkdir(parents=True, exist_ok=True)
    log_line(logs / 'starts.jsonl', {'at': time.time(), 'pid': os.getpid(), 'ppid': os.getppid(), 'argv': args,
                                     'cwd': os.getcwd(), 'env_names': sorted(os.environ),
                                     'checker': CHECKER_ENV in os.environ})
    if not args or args[0] != 'acp':
        os.execv(real, [real, *args])
    child = subprocess.Popen([real, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, lambda signum, frame: child.send_signal(signum))
    record, lock = logs / f'acp-{os.getpid()}.jsonl', threading.Lock()
    inbound = threading.Thread(target=pump, args=(sys.stdin.buffer, child.stdin, record, 'in', lock), daemon=True)
    outbound = threading.Thread(target=pump, args=(child.stdout, sys.stdout.buffer, record, 'out', lock))
    inbound.start()
    outbound.start()
    code = child.wait()
    outbound.join(5)
    log_line(logs / 'starts.jsonl', {'at': time.time(), 'pid': os.getpid(), 'exit': code})
    return code


if __name__ == '__main__':
    sys.exit(main())
