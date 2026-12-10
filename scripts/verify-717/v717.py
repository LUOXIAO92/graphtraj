"""Task 717 real-host helper, run by steps.zsh with <RT>/bin/python -I. Every subcommand prints lines that steps.zsh
turns into checks ("PASS ...", "FAIL ...", "FACT ...") and exits non-zero when one of its own checks fails. Only the
isolated projects, the marked Pi directories and the evidence directory are written; no credential value is printed."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import yaml

MARK = '.made-by-verify-717'
ROLE_GROUP, ROLE_NAME = 'probe717', 'engineer'
ROLE = f'{ROLE_GROUP}.{ROLE_NAME}'
# The isolated Pi agent directory's providers: the selected one, a decoy with its own stored login, and one with no
# login at all (item 3). The keys are made-up loopback tokens, never real credentials.
SELECTED, DECOY, NOLOGIN = 'mock717', 'decoy717', 'nologin717'
MODEL, DECOY_MODEL, NOLOGIN_MODEL = 'mock-model-717', 'decoy-model-717', 'model-717'
TOKEN = 'mock-token-717-selected'
DECOY_TOKEN = 'mock-token-717-decoy'
FAILED = [0]


def say(ok, text):
    print(('PASS ' if ok else 'FAIL ') + text, flush=True)
    if not ok:
        FAILED[0] = 1
    return ok


def fact(text):
    print('FACT ' + text, flush=True)


def one_line(text, limit=300):
    return ' '.join(str(text).split())[:limit]


def run(argv, cwd, timeout=180, stdin=None):
    done = subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, text=True, timeout=timeout, input=stdin)
    return done.returncode, done.stdout, done.stderr


def git(cwd, *arguments):
    code, out, err = run(['git', '-c', 'user.name=verify-717', '-c', 'user.email=verify-717@invalid', *arguments], cwd)
    if code:
        raise SystemExit(f'git {" ".join(arguments)}: {err.strip()}')
    return out.strip()


# ------------------------------------------------------------------------------------------------- isolated Pi agent dir
def write_agent(agent, port):
    """models.json with the three loopback providers and auth.json (0600) with the selected and the decoy login."""
    agent = Path(agent)
    agent.mkdir(parents=True, exist_ok=True)
    base = f'http://127.0.0.1:{port}/v1'
    providers = {name: {'baseUrl': base, 'api': 'openai-completions', 'models': [{'id': model}]}
                 for name, model in ((SELECTED, MODEL), (DECOY, DECOY_MODEL), (NOLOGIN, NOLOGIN_MODEL))}
    (agent / 'models.json').write_text(json.dumps({'providers': providers}, indent=1))
    auth = agent / 'auth.json'
    auth.unlink(missing_ok=True)
    descriptor = os.open(auth, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w') as stream:
        json.dump({SELECTED: {'type': 'api_key', 'key': TOKEN}, DECOY: {'type': 'api_key', 'key': DECOY_TOKEN}}, stream)


def listing(directory):
    """Every entry under ``directory`` with its kind, size and SHA-256 (files), for a before/after comparison."""
    rows = []
    for path in sorted(Path(directory).rglob('*')):
        if path.is_symlink():
            rows.append(f'{path.relative_to(directory)} link')
        elif path.is_file():
            rows.append(f'{path.relative_to(directory)} {path.stat().st_size} {hashlib.sha256(path.read_bytes()).hexdigest()[:16]}')
        else:
            rows.append(f'{path.relative_to(directory)} dir')
    return rows


# ----------------------------------------------------------------------------------------------------- loopback provider
class Mock:
    """A loopback OpenAI-compatible chat completions endpoint that answers every streamed request with one text reply
    naming the marker it found in the last user message; it records the Authorization it got (as a label, never the
    value) and keeps every request body in the evidence directory."""

    def __init__(self, evidence):
        self.evidence = Path(evidence)
        self.requests = []
        mock = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *args):
                return

            def do_GET(self):
                body = json.dumps({'object': 'list', 'data': [{'id': MODEL, 'object': 'model'}]}).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get('Content-Length') or 0))
                try:
                    request = json.loads(raw or b'{}')
                except ValueError:
                    request = {}
                text = json.dumps(request.get('messages') or [])
                markers = re.findall(r'(FIRST|SEND|RESUME|HOME|REAL)-717', text)
                marker = markers[-1] if markers else 'NONE'
                header = self.headers.get('Authorization') or ''
                label = {f'Bearer {TOKEN}': 'selected', f'Bearer {DECOY_TOKEN}': 'decoy'}.get(header, 'other' if header else 'none')
                mock.requests.append({'path': self.path, 'marker': marker, 'authorization': label,
                                      'stream': bool(request.get('stream')), 'model': request.get('model')})
                (mock.evidence / f'mock-request-{len(mock.requests)}.json').write_text(json.dumps(
                    {'path': self.path, 'authorization': label, 'body': request}, indent=1))
                # Long enough for the projected-login watcher to see the private auth.json during the run.
                time.sleep(1.5)
                reply = f'{marker}-717 MOCK-REPLY'
                chunks = [{'role': 'assistant', 'content': reply}, {}]
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.send_header('Cache-Control', 'no-cache')
                self.send_header('Connection', 'close')
                self.end_headers()
                for index, delta in enumerate(chunks):
                    chunk = {'id': 'chatcmpl-717', 'object': 'chat.completion.chunk', 'created': int(time.time()),
                             'model': request.get('model') or MODEL,
                             'choices': [{'index': 0, 'delta': delta, 'finish_reason': 'stop' if index else None}]}
                    self.wfile.write(f'data: {json.dumps(chunk)}\n\n'.encode())
                usage = {'id': 'chatcmpl-717', 'object': 'chat.completion.chunk', 'created': int(time.time()),
                         'model': request.get('model') or MODEL, 'choices': [],
                         'usage': {'prompt_tokens': 10, 'completion_tokens': 3, 'total_tokens': 13}}
                self.wfile.write(f'data: {json.dumps(usage)}\n\ndata: [DONE]\n\n'.encode())
                self.wfile.flush()
                self.close_connection = True

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Watcher:
    """Poll the data root for the projected <native>/agent/auth.json while a run is live; record its form and keys."""

    def __init__(self, root):
        self.root = Path(root)
        self.seen = {}
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()

    def loop(self):
        while not self.stopping.is_set():
            for path in self.root.rglob('agent/auth.json'):
                try:
                    info = os.lstat(path)
                    link = stat.S_ISLNK(info.st_mode)
                    keys = None if link else sorted(json.loads(path.read_text()))
                except (OSError, ValueError):
                    continue
                self.seen[str(path)] = {'link': link, 'mode': oct(stat.S_IMODE(info.st_mode)), 'keys': keys}
            time.sleep(0.05)

    def stop(self):
        self.stopping.set()
        self.thread.join(5)


def on_disk(root, name):
    return sorted(str(p) for p in Path(root).rglob(name) if p.parent.name == 'agent' or name.endswith('.lock'))


def policies(root):
    found = []
    for path in sorted(Path(root).rglob('pi-policy.json')):
        try:
            found.append((path, json.loads(path.read_text())))
        except (OSError, ValueError):
            pass
    return found


def scan(root, *needles):
    """Files under ``root`` (sessions, stderr, records) that contain one of ``needles``: {needle: [relative paths]}."""
    hits = {needle: [] for needle in needles}
    for path in Path(root).rglob('*'):
        if not path.is_file() or path.stat().st_size > 20_000_000:
            continue
        try:
            text = path.read_text(errors='replace')
        except OSError:
            continue
        for needle in needles:
            if needle in text:
                hits[needle].append(str(path.relative_to(root)))
    return hits


def broad_dirs(home):
    return {home / name for name in ('.local', '.local/share', '.local/lib', '.local/bin', '.config', '.cache')}


# ----------------------------------------------------------------------------------------------------------- Pi runs
def pirun(label, base, evidence, sandbox_python, sandbox_path, executable, phases, real_model='', real_agent='',
          local_binding='1'):
    """Create a Pi child through RT's graftling AgentControl and the public pi_child_driver (real pi, real srt), then
    send and resume as ``phases`` says; check the projected login, the policy and the cleanup after each execution."""
    from graftling import AgentControl, Binding, Caller
    from graftling.pi.host import pi_child_driver

    base, evidence = Path(base).resolve(), Path(evidence)
    evidence.mkdir(parents=True, exist_ok=True)
    root, work = base / 'data', base / 'work'
    for directory in (root, work):
        directory.mkdir(parents=True, exist_ok=True)
    (work / 'README.md').write_text('717 Pi probe working directory.\n')
    mock = None
    if real_model:
        provider, _, model = real_model.partition('/')
        agent = Path(real_agent).expanduser().resolve()
        fact(f'{label} real model {provider}/{model} from the native agent directory (VERIFY717_REAL_*); '
             'only its keys are read here, never a value')
    else:
        provider, model, agent = SELECTED, MODEL, base / 'agent'
        try:
            mock = Mock(evidence)
        except OSError as error:
            say(False, f'{label} the loopback provider binds 127.0.0.1 ({type(error).__name__}: {error})')
            return 1
        write_agent(agent, mock.port)
        fact(f'{label} loopback provider {SELECTED}/{MODEL} at 127.0.0.1:{mock.port} in an isolated Pi agent directory '
             f'(auth.json holds {SELECTED} and the decoy {DECOY}; no api_key_env, no base_url)')
    source_auth = agent / 'auth.json'
    stored = sorted(json.loads(source_auth.read_text())) if source_auth.is_file() else []
    fact(f'{label} source auth.json providers: {stored}')
    if provider not in stored:
        say(False, f'{label} the source auth.json holds a stored login for {provider} (native stored login under test)')
        return 1
    before = listing(agent)
    settings = {'provider': provider, 'model': model, 'agent_dir': str(agent), 'sandbox_python': sandbox_python,
                'sandbox_path': sandbox_path, 'worktree_access': 'read'}
    if executable:
        settings['executable'] = executable
    if local_binding == '1' and mock is not None:
        settings['allow_local_binding'] = True
    fact(f'{label} pi settings: {json.dumps({k: v for k, v in settings.items() if k != "sandbox_path"})}')
    watcher = Watcher(root)
    rc = 0
    try:
        driver = pi_child_driver(settings, work, root)
        control = AgentControl(root, {'pi': driver})
        caller = Caller(host='verify-717', agent=None)
        binding = Binding(caller)
        agent_ref = None
        for phase in phases:
            marker = f'{phase.upper()}-717'
            instruction = f'Reply with exactly one line: {marker} and nothing else. Use no tool.'
            sent = len(mock.requests) if mock else 0
            watcher.seen.clear()
            started = time.time()
            if phase in ('first', 'home', 'real'):
                outcome = control.create('pi', instruction, binding, name=f'c717-{label}')
                agent_ref = outcome.agent
            elif phase == 'send':
                outcome = control.send(agent_ref, instruction, binding)
            else:
                outcome = control.resume(agent_ref, binding, instruction)
            fact(f'{label} {phase}: {"create" if phase in ("first", "home", "real") else phase} -> agent {agent_ref}; '
                 f'{one_line(json.dumps(outcome.result), 200)}')
            waited = control.wait(agent_ref, caller, 600)
            result = waited.result
            (evidence / f'{label}-{phase}-wait.json').write_text(json.dumps(result, indent=1, default=str))
            text = json.dumps(result, default=str)
            last = result.get('last_result') or {}
            reply = last.get('last_message') or ''
            say(last.get('outcome') == 'completed' and marker in reply and not waited.failed,
                f'{label} {phase}: the Pi execution completed and its reply names {marker} '
                f'({time.time() - started:.0f} s; state {result.get("state")}; outcome {last.get("outcome")}; '
                f'last_message {one_line(reply, 80)!r}; error {one_line(json.dumps(last.get("error")), 260)})')
            for needle in ('EPERM', 'auth.json.lock', 'MODULE_NOT_FOUND', 'Cannot find module'):
                if needle in text:
                    say(False, f'{label} {phase}: the result mentions {needle}')
            if mock is not None:
                mine = mock.requests[sent:]
                say(bool(mine) and all(r['authorization'] == 'selected' for r in mine),
                    f'{label} {phase}: the loopback provider got {len(mine)} request(s), each authorized with the '
                    f'selected provider\'s stored login ({[r["authorization"] for r in mine]})')
            seen = dict(watcher.seen)
            (evidence / f'{label}-{phase}-projected.json').write_text(json.dumps(seen, indent=1))
            good = len(seen) == 1 and all(not v['link'] and v['mode'] == '0o600' and v['keys'] == [provider]
                                          for v in seen.values())
            say(good, f'{label} {phase}: during the run <native>/agent/auth.json was a private 0600 regular file '
                      f'holding only {provider} ({one_line(json.dumps(list(seen.values())), 200)})')
            left = on_disk(root, 'auth.json') + on_disk(root, 'auth.json.lock')
            say(not left, f'{label} {phase}: after the execution no <native>/agent/auth.json or auth.json.lock is on disk '
                          f'({left or "none"})')
            found = policies(root)
            say(bool(found), f'{label} {phase}: pi-policy.json written ({len(found)})')
            for path, policy in found:
                (evidence / f'{label}-{phase}-pi-policy.json').write_text(json.dumps(policy, indent=1))
                fs = policy.get('filesystem') or {}
                allow = [Path(p) for p in fs.get('allowRead') or []]
                # Linked native files (models.json, settings.json, ...) are granted by design; no grant may cover
                # the source auth.json: neither the file, nor the source directory or an ancestor of it.
                exposed = [str(p) for p in allow if source_auth == p or source_auth.is_relative_to(p)]
                say(not exposed, f'{label} {phase}: no allowRead entry grants the source auth.json (the file, the source '
                                 f'agent directory or an ancestor; {exposed or "none"}; granted inside the source: '
                                 f'{[p.name for p in allow if p.is_relative_to(agent)]})')
                say(str(agent) in (fs.get('denyRead') or []) and str(agent) in (fs.get('denyWrite') or []),
                    f'{label} {phase}: the source agent directory is in denyRead and denyWrite')
                home = Path.home().resolve()
                wide = [str(p) for p in allow if home.is_relative_to(p) or p in broad_dirs(home)]
                say(not wide, f'{label} {phase}: allowRead names neither the Home, an ancestor of it, nor ~/.local, '
                              f'~/.local/share, ~/.local/lib, ~/.local/bin, ~/.config, ~/.cache ({wide or "none"})')
                if executable:
                    target = Path(executable).resolve()
                    package = next((p for p in target.parents if p.parent.parent.name == 'node_modules'
                                    and p.parent.name.startswith('@')), target.parent)
                    say(str(package) in [str(p) for p in allow] and str(package) in (fs.get('denyWrite') or []),
                        f'{label} {phase}: the Home-installed Pi package {package} is in allowRead and denyWrite')
        after = listing(agent)
        say(before == after, f'{label}: the source agent directory is byte-for-byte unchanged (no lock, no write; '
                             f'{len(after)} entries)')
        hits = scan(root, 'EPERM', 'auth.json.lock', 'MODULE_NOT_FOUND', 'Cannot find module')
        (evidence / f'{label}-scan.json').write_text(json.dumps(hits, indent=1))
        for needle, files in hits.items():
            say(not files, f'{label}: no record under the data root mentions {needle} ({files[:4] or "none"})')
        if agent_ref:
            retired = control.retire(agent_ref, caller)
            fact(f'{label} retire: {one_line(json.dumps(retired.result), 160)}')
    except Exception as error:  # noqa: BLE001  (every failure is reported as a FAIL with its type and text)
        say(False, f'{label}: {type(error).__name__}: {one_line(error, 400)}')
    finally:
        watcher.stop()
        if mock is not None:
            mock.close()
    left = on_disk(root, 'auth.json')
    say(not left, f'{label}: at the end no projected auth.json remains under the data root ({left or "none"})')
    return rc or FAILED[0]


# ------------------------------------------------------------------------------------------------- single repository
def body(task_id, title):
    return ('---\ndifficulty: low\ndifficulty_reason: 717 probe\nexecution_budget:\n  estimated_minutes:\n'
            f'    total: 15\n  estimation_note: 717 probe\n  planned_sessions:\n    {ROLE_NAME}: 1\n'
            f'  correction_rounds: 0\n  on_exceed: Notify the caller\n---\n# {title}\n\n717 probe Task {task_id}.\n')


def prepare(project, gt, agent, sandbox_python, sandbox_path):
    """A single repository that COMMITS .graphtraj/config.yml and roles.yml, setup, and Task 1 ready."""
    from graphtraj.configuration.project_configuration import default_configuration_content
    from graphtraj.workspace.project_files import GRAPHTRAJ_IGNORE

    root = Path(project)
    write_agent(agent, 9)   # item 3 lists models only; the port is never contacted
    git(root, 'init', '-q', '--initial-branch=main')
    (root / 'README.md').write_text('# 717 isolated single repository\n')
    (root / '.gitignore').write_text(MARK + '\n')
    (root / 'src').mkdir(exist_ok=True)
    (root / 'src' / 'probe.txt').write_text('717 subdirectory\n')
    data = root / '.graphtraj'
    data.mkdir(exist_ok=True)
    config = yaml.safe_load(default_configuration_content(root, root)) or {}
    config.setdefault('task_graph', {})['exempt_tasks'] = ['1']
    (data / 'config.yml').write_text(yaml.safe_dump(config, sort_keys=False))
    (data / 'roles.yml').write_text(yaml.safe_dump({
        'roles': {ROLE_GROUP: {ROLE_NAME: {'runtime': 'pi', 'model': f'{NOLOGIN}/{NOLOGIN_MODEL}', 'reports': ['engineer.md'],
                                          'pi': {'agent_dir': str(Path(agent).resolve()), 'sandbox_python': sandbox_python,
                                                 'sandbox_path': sandbox_path}}}},
        'role_tree': {ROLE: {}}}, sort_keys=False))
    (data / '.gitignore').write_text(GRAPHTRAJ_IGNORE)
    git(root, 'add', '.')
    git(root, 'commit', '-q', '-m', 'isolated 717 project with committed GraphTraj configuration')
    code, out, err = run([gt, 'setup'], root, stdin='y\n' * 4)
    tracked = git(root, 'ls-files', '.graphtraj')
    print(f'setup exit {code}: {one_line((out + err).strip().splitlines()[-1] if (out + err).strip() else "")}')
    print(f'committed: {" ".join(tracked.split())}')
    ok = code == 0 and {'.graphtraj/config.yml', '.graphtraj/roles.yml'} <= set(tracked.split())
    directory = data / 'probe-717'
    directory.mkdir(exist_ok=True)
    document = {'task_id': '1', 'task_name': 'probe-1', 'source': 'local:717-1', 'title': 'probe 1',
                'body': body('1', 'probe 1'), 'dependencies': [], 'dependency_artifacts': {},
                'schema_version': 2, 'parent_id': None,
                'disposition': 'active', 'replaced_by': [], 'retirement_reason': None}
    (directory / 'task-1.yml').write_text(yaml.safe_dump(document, sort_keys=False))
    code, out, err = run([gt, 'task', 'register', '--task-file', directory / 'task-1.yml'], root)
    print(f'task register exit {code}: {one_line(out + err, 160)}')
    ok &= code == 0
    (directory / 'evidence.md').write_text('717 probe.\n')
    (directory / 'state-1.yml').write_text(yaml.safe_dump({
        'task_id': '1', 'status': 'ready', 'active_team_ordinal': None, 'worktree': None, 'branch': None,
        'current_candidate': None, 'caused_by_event_ids': [], 'evidence_refs': ['.graphtraj/probe-717/evidence.md']}))
    code, out, err = run([gt, 'task', 'update', '--state-file', directory / 'state-1.yml'], root)
    print(f'task update ready exit {code}: {one_line(out + err, 160)}')
    ok &= code == 0
    return 0 if ok else 1


def item3(project, gt, evidence):
    """graphtraj delivery --swarm-input for a Pi role whose provider/model the host Pi does not list (no login)."""
    evidence = Path(evidence)
    path = evidence / 'swarm.yml'
    path.write_text(yaml.safe_dump({'tasks': [{'task_id': '1', 'task_name': 'probe-1', 'role': ROLE,
                                               'instruction': 'Reply with ITEM3-717.'}]}, sort_keys=False))
    code, out, err = run([gt, 'delivery', '--swarm-input', path], project, timeout=300)
    (evidence / 'swarm-output.txt').write_text(out + err)
    text = out + err
    fact(f'item3 swarm exit {code}: {one_line(text, 600)}')
    wanted = (f"Pi lists no available model '{NOLOGIN}/{NOLOGIN_MODEL}' in the host environment "
              '(check stored Pi login or provider API key environment variable).')
    say(wanted in ' '.join(text.split()), f'item3 the diagnosis names {NOLOGIN}/{NOLOGIN_MODEL} and points to the stored '
                                          f'Pi login and the provider API key environment variable')
    say('did not expose a supported native destination' not in text,
        'item3 the generic "did not expose a supported native destination" message is not given instead')
    try:
        failed = [t for t in (yaml.safe_load(out) or {}).get('tasks') or [] if t.get('launch_status') == 'failed']
    except yaml.YAMLError:
        failed = []
    codes = [(t.get('error') or {}).get('code') for t in failed]
    # graftling raises ROLE_CONFIG_UNSUPPORTED; the swarm result names it in GraphTraj's public form.
    say(code != 0 and len(failed) == 1 and codes[0] in ('invalid-config', 'ROLE_CONFIG_UNSUPPORTED'),
        f'item3 the swarm exits non-zero and Task 1 is launch_status failed with a role configuration error '
        f'(exit {code}; codes {codes}); no Session was launched')
    say(TOKEN not in text and DECOY_TOKEN not in text, 'item3 no stored login value appears in the output')
    return FAILED[0]


def item4(project, gt, evidence):
    """dev, a Task Worktree and <task-worktree>/src resolve to <repo> for task graph, worldline read, doctor, runtimes."""
    from types import SimpleNamespace

    from graphtraj.teams.team_round import prepare_task_worktree
    from graphtraj.workspace.runner_project import discover_project

    root = Path(project).resolve()
    evidence = Path(evidence)
    fact('item4 the clean environment has no GRAPHTRAJ_CLI_CONNECTION: '
         f'{"GRAPHTRAJ_CLI_CONNECTION" not in os.environ} (outside any Agent Session)')
    worktree = prepare_task_worktree(discover_project(root), SimpleNamespace(task_id='1', task_name='probe-1'))
    integration = root / '.graphtraj' / '.agent-worktrees' / 'dev'
    places = [('dev', integration), ('task-worktree', worktree), ('task-worktree/src', worktree / 'src')]
    for name, where in places:
        say(where.is_dir(), f'item4 {name} exists at <repo>/{where.relative_to(root)}')
    say((worktree / '.graphtraj' / 'config.yml').is_file(), 'item4 the Task Worktree checks out the committed .graphtraj/config.yml')
    commands = {'task graph': ['task', 'graph', '--view', 'full'], 'worldline read': ['worldline', 'read'],
                'doctor': ['doctor'], 'runtimes': ['runtimes']}
    reference = {}
    for label, arguments in commands.items():
        code, out, err = run([gt, *arguments], root)
        (evidence / f'repo-{label.replace(" ", "-")}.txt').write_text(out + err)
        reference[label] = (code, out)
        say(code == 0, f'item4 <repo>: graphtraj {label} exits 0 (reference)')
    ids = sorted(str(t['task_id']) for t in (yaml.safe_load(reference['task graph'][1]) or {}).get('tasks') or [])
    say(ids == ['1'], f'item4 <repo>: the real Task graph holds Task 1 ({ids})')
    for name, where in places:
        if not where.is_dir():
            continue
        for label, arguments in commands.items():
            code, out, err = run([gt, *arguments], where)
            (evidence / f'{name.replace("/", "-")}-{label.replace(" ", "-")}.txt').write_text(out + err)
            if label == 'task graph':
                got = sorted(str(t['task_id']) for t in (yaml.safe_load(out) or {}).get('tasks') or []) if code == 0 else None
                say(code == 0 and got == ids and out == reference[label][1],
                    f'item4 {name}: graphtraj task graph exits 0 and reads the real graph of <repo> ({got}; '
                    f'identical to <repo>: {out == reference[label][1]}; {one_line(err, 160) or "no stderr"})')
            else:
                same = out.replace(str(where), '<cwd>') == reference[label][1].replace(str(root), '<cwd>') or out == reference[label][1]
                # runtimes prints the project path; doctor and worldline read print no path, so equality with <repo>
                # (where a derived checkout read as its own project or a subdirectory would fail) is their evidence.
                names_root = str(root) in out or label != 'runtimes'
                say(code == 0 and same and names_root,
                    f'item4 {name}: graphtraj {label} exits 0 and answers for <repo> (identical to <repo>: {same}; '
                    f'{one_line((out + err).replace(str(root), "<repo>"), 200)})')
    return FAILED[0]


def main():
    command, arguments = sys.argv[1], sys.argv[2:]
    if command == 'pirun':
        label, base, evidence, python, path, executable, phases, real_model, real_agent, binding = arguments
        return pirun(label, base, evidence, python, path, executable, phases.split(','), real_model, real_agent, binding)
    if command == 'prepare':
        return prepare(*arguments)
    if command == 'item3':
        return item3(*arguments)
    if command == 'item4':
        return item4(*arguments)
    raise SystemExit(f'unknown subcommand {command}')


if __name__ == '__main__':
    sys.exit(main())
