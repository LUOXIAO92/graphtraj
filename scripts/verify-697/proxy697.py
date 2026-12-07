"""Task 697 recording proxy (python -I proxy697.py <real program> <starts.jsonl> <args...>).

Records one line per start (time, pid, parent pid, cwd, program name, argument count, the variable NAMES only and
whether a GraphTraj completion-checker marker name is set), then replaces itself with the real program through
os.execv. The pid stays the same, so the host-alive check of the quiet delay sees the real program. No argument
value and no variable value is written.
"""
import json
import os
import sys
import time

real, log, args = sys.argv[1], sys.argv[2], sys.argv[3:]
names = sorted(os.environ)
try:
    os.makedirs(os.path.dirname(log), exist_ok=True)
    with open(log, 'a', encoding='utf-8') as stream:
        stream.write(json.dumps({
            'at': time.time(), 'pid': os.getpid(), 'ppid': os.getppid(), 'cwd': os.getcwd(),
            'program': os.path.basename(real), 'argc': len(args),
            'first': args[0] if args and args[0] in ('-p', '--print', 'exec', 'acp', 'app-server', 'resume', 'fork') else None,
            'checker': any('FINALIZE' in n or 'CHECKER' in n for n in names),
            'names': [n for n in names if n.startswith(('GRAPHTRAJ_', 'GRAFTLING_', 'CODEX_', 'CLAUDE'))],
        }, sort_keys=True) + '\n')
except OSError:
    pass
os.execv(real, [real, *args])
