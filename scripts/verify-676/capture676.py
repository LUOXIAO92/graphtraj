"""Task 676 diagnostic hook: record what Antigravity hands a hook, answer neutrally, change nothing.

Run by Antigravity from the hook group ``capture-676`` that steps.zsh setup adds to a plugin's ``hooks.json``
BESIDE graftling's or GraphTraj's own group (which stays as configuration --write wrote it):

    python -I capture676.py <event> <record file> <channel file> <server module>

It appends one JSON line to <record file>: the hook's stdin JSON as given, the event, this process's pid and
ancestry, the NAMES of its environment variables (never a value), the ``parent`` pid in the host's live channel
file and, for the plugin's MCP server (macOS KERN_PROCARGS2), the NAMES of the ``ANTIGRAVITY_*`` variables it was
started with (672's facts). New in 676: ``transcript``, read from the stdin's ``transcriptPath`` (Antigravity's
own conversation transcript; every hook input of the real agy CLI carried it in 672's capture): its size and, for
each of MARKERS, how many times the marker text occurs in it at this moment. Only counts are kept, never text,
so judge can tell in which turn a marker (WOKE-676-A, the guidance, register-agentapi's output) first appeared.

It prints what the product's hook prints for a call it does not handle ({"decision": "allow"} for PreToolUse,
{} otherwise) and exits 0, so Antigravity decides exactly as without it; capture-676's run_command entry is a
PostToolUse one (it cannot change a decision). Any error is recorded by type name only.
"""
import fcntl
import json
import os
import shutil
import subprocess
import sys
import time

event = sys.argv[1] if len(sys.argv) > 1 else ''
neutral = {'decision': 'allow'} if event == 'PreToolUse' else {}

# Marker texts counted in the transcript at every hook run (counts only).
MARKERS = {
    'woke_a': 'WOKE-676-A', 'woke_b': 'WOKE-676-B',
    'guide': 'cannot push child Agent notices into this conversation yet',   # graftling's GUIDE text
    'took': 'host took agentapi', 'kept': 'host already holds agentapi', 'register_failed': 'register-agentapi failed',
    'no_guidance': 'NO GUIDANCE 676', 'scan': 'TOKEN-SCAN-676', 'no_main_notices': 'no main_notices',
}
TRANSCRIPT_LIMIT = 64 << 20


def transcript_facts(document: dict) -> dict | None:
    """Size and marker counts of the transcript the hook input names; None when it names none."""
    path = document.get('transcriptPath') if isinstance(document, dict) else None
    if not isinstance(path, str) or not path:
        return None
    try:
        size = os.path.getsize(path)
        with open(path, 'rb') as stream:
            data = stream.read(TRANSCRIPT_LIMIT)
    except OSError as error:
        return {'path': path, 'readable': False, 'error': type(error).__name__}
    return {'path': path, 'readable': True, 'size': size, 'truncated': size > TRANSCRIPT_LIMIT,
            'markers': {key: data.count(text.encode()) for key, text in MARKERS.items()}}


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


def process_table() -> dict:  # used only off macOS
    """{pid: (ppid, command line)} of every process /bin/ps lists."""
    table = {}
    listing = subprocess.run(['/bin/ps', '-A', '-ww', '-o', 'pid=,ppid=,command='], capture_output=True,
                             text=True, timeout=10).stdout
    for line in listing.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            table[int(parts[0])] = (int(parts[1]), parts[2])
    return table


def ancestry() -> list:
    """This process and its ancestors, nearest first: [pid, ppid, executable name]."""
    if sys.platform == 'darwin':
        return kernel_ancestry()
    table = process_table()
    chain, pid = [], os.getpid()
    while pid in table and len(chain) < 64:
        ppid, name = table[pid]
        chain.append([pid, ppid, name.split()[0] if name else ''])
        if ppid in (0, pid):
            break
        pid = ppid
    return chain


def process_arguments(pid: int) -> tuple[list, dict] | None:
    """macOS: (argv, environment) a process was started with (KERN_PROCARGS2), or None when unreadable."""
    import ctypes
    libc = ctypes.CDLL('/usr/lib/libc.dylib', use_errno=True)
    size = ctypes.c_size_t(1 << 20)
    buffer = ctypes.create_string_buffer(size.value)
    mib = (ctypes.c_int * 3)(1, 49, pid)                                       # CTL_KERN, KERN_PROCARGS2
    if libc.sysctl(mib, 3, buffer, ctypes.byref(size), None, 0) != 0:
        return None
    raw = buffer.raw[:size.value]
    argc = int.from_bytes(raw[:4], 'little')
    rest = raw[4:]
    rest = rest[rest.index(b'\0'):].lstrip(b'\0')                              # skip the executable path
    strings = [item.decode(errors='replace') for item in rest.split(b'\0')]
    environment = {}
    for item in strings[argc:]:
        if not item:
            break
        name, _, value = item.partition('=')
        environment[name] = value
    return strings[:argc], environment


def children(parent: int) -> list:
    """The pids whose parent is ``parent``: macOS libproc, else /bin/ps."""
    if sys.platform == 'darwin':
        import ctypes
        libproc = ctypes.CDLL('/usr/lib/libproc.dylib', use_errno=True)
        buffer = (ctypes.c_int * 4096)()
        count = libproc.proc_listchildpids(parent, buffer, ctypes.sizeof(buffer))
        return [buffer[index] for index in range(max(count, 0))]
    listing = subprocess.run(['/bin/ps', '-A', '-o', 'pid=,ppid='], capture_output=True, text=True, timeout=10).stdout
    return [int(pid) for pid, ppid in (line.split() for line in listing.splitlines()) if int(ppid) == parent]


def server_facts(parent: int | None, module: str) -> dict | None:
    """Names-only facts about the plugin's MCP server: a child of ``parent`` whose arguments name ``module``."""
    if parent is None or not module or sys.platform != 'darwin':
        return None
    for pid in sorted(children(parent)):
        started = process_arguments(pid)
        if started is None or module not in started[0] or 'serve' not in started[0]:
            continue
        environment = started[1]
        names = sorted(name for name in environment if name.upper().startswith('ANTIGRAVITY_'))
        named = next((value for name, value in environment.items() if name.upper() == 'ANTIGRAVITY_AGENTAPI_EXE'),
                     None)
        return {'found': True, 'pid': pid, 'environment_readable': True, 'antigravity_names': names,
                'agentapi_exe_is_file': bool(named) and os.path.isfile(named),
                'agentapi_on_path': shutil.which('agentapi', path=environment.get('PATH', '')) is not None}
    return {'found': False}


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
    record['transcript'] = transcript_facts(record.get('input') or {})
    record['pid'] = os.getpid()
    record['cwd'] = os.getcwd()
    record['channel_parent'] = channel_parent(sys.argv[3]) if len(sys.argv) > 3 else None
    record['env_names'] = sorted(os.environ)
    record['ancestry'] = ancestry()
    try:
        record['server'] = server_facts(record['channel_parent'], sys.argv[4] if len(sys.argv) > 4 else '')
    except Exception as error:  # noqa: BLE001
        record['server'] = {'found': False, 'error': type(error).__name__}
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
