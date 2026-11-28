"""Task 659 diagnostic hook: record what Antigravity hands a hook, answer neutrally, change nothing.

Run by Antigravity from the hook group ``capture-659`` that steps.zsh setup adds to a plugin's
``hooks.json`` beside graftling's or GraphTraj's own group:

    python -I capture659.py <event> <record file> <channel file>

It appends one JSON line to <record file>: the hook's stdin JSON as given, the event, this process's
pid and its ancestry (pid, ppid, executable name: sysctl on macOS, else /bin/ps), the NAMES of its environment
variables (never a value), the JSON keys only of ANTIGRAVITY_SOURCE_METADATA, and the ``parent`` pid
named in the host's live channel file (the pid only; the address is never read out). It prints what
graftling's own hook prints for a call it does not handle ({"decision": "allow"} for PreToolUse, {}
otherwise) and exits 0, so Antigravity decides exactly as without it. It never fails open or closed
on its own error: any error is recorded by type name only and the neutral answer is still printed.
"""
import fcntl
import json
import os
import subprocess
import sys
import time

event = sys.argv[1] if len(sys.argv) > 1 else ''
neutral = {'decision': 'allow'} if event == 'PreToolUse' else {}


def kernel_ancestry() -> list:
    """macOS: [pid, ppid, executable name] up the tree from sysctl KERN_PROC_PID (no process is started)."""
    import ctypes
    libc = ctypes.CDLL('/usr/lib/libc.dylib', use_errno=True)
    chain, pid = [], os.getpid()
    while pid > 0 and len(chain) < 64:
        buffer, size = ctypes.create_string_buffer(648), ctypes.c_size_t(648)   # sizeof(struct kinfo_proc)
        mib = (ctypes.c_int * 4)(1, 14, 1, pid)                                 # CTL_KERN, KERN_PROC, KERN_PROC_PID
        if libc.sysctl(mib, 4, buffer, ctypes.byref(size), None, 0) != 0 or size.value == 0:
            break
        raw = buffer.raw
        ppid = int.from_bytes(raw[560:564], 'little')                           # kp_eproc.e_ppid
        chain.append([pid, ppid, raw[243:260].split(b'\0')[0].decode(errors='replace')])   # kp_proc.p_comm
        if ppid == pid:
            break
        pid = ppid
    return chain


def ancestry() -> list:
    """This process and its ancestors, nearest first: [pid, ppid, executable name]."""
    if sys.platform == 'darwin':
        chain = kernel_ancestry()
        if chain:
            return chain
    table = {}
    listing = subprocess.run(['/bin/ps', '-A', '-o', 'pid=,ppid=,comm='], capture_output=True, text=True,
                             timeout=10).stdout
    for line in listing.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            table[int(parts[0])] = (int(parts[1]), parts[2])
    chain, pid = [], os.getpid()
    while pid in table and len(chain) < 64:
        ppid, name = table[pid]
        chain.append([pid, ppid, name])
        if ppid in (0, pid):
            break
        pid = ppid
    return chain


def metadata_keys():
    """The JSON keys of ANTIGRAVITY_SOURCE_METADATA, or a type name; never a value."""
    if 'ANTIGRAVITY_SOURCE_METADATA' not in os.environ:
        return None
    try:
        value = json.loads(os.environ['ANTIGRAVITY_SOURCE_METADATA'])
    except ValueError:
        return 'not-json'
    return sorted(value) if isinstance(value, dict) else type(value).__name__


def channel_parent(path: str):
    """The pid that started the host, from its live channel file; None when absent."""
    try:
        value = json.loads(open(path, encoding='utf-8').read()).get('parent')
    except (OSError, ValueError, AttributeError):
        return None
    return value if isinstance(value, int) else None


record = {'time': time.time(), 'event': event}
try:
    raw = sys.stdin.read()
    try:
        record['input'] = json.loads(raw)
    except ValueError:
        record['input_unparsed_length'] = len(raw)
    record['pid'] = os.getpid()
    record['cwd'] = os.getcwd()
    record['channel_parent'] = channel_parent(sys.argv[3]) if len(sys.argv) > 3 else None
    record['env_names'] = sorted(os.environ)
    record['source_metadata_keys'] = metadata_keys()
    record['ancestry'] = ancestry()
except Exception as error:  # noqa: BLE001 - a diagnostic hook never changes the decision
    record['capture_error'] = type(error).__name__
try:
    with open(sys.argv[2], 'a', encoding='utf-8') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.write(json.dumps(record, ensure_ascii=False) + '\n')
except Exception:  # noqa: BLE001
    pass
sys.stdout.write(json.dumps(neutral) + '\n')
sys.stdout.flush()
