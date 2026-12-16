"""Task 728 real-host helper, run by steps.zsh with <RT>/bin/python -I.

Every subcommand prints lines that steps.zsh turns into checks ("PASS ...",
"FAIL ...", "FACT ...") and exits non-zero when any check fails. Only isolated
marked directories and the evidence directory are written; no secret value is
ever printed or written to evidence.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

import yaml

MARK = '.made-by-verify-728'
ROLE_GROUP = 'probe728'

# Synthetic loopback identifiers and tokens; never real credentials or endpoints.
MOCK_PROVIDER = 'mock728'
MOCK_MODEL = 'model-728'
CUSTOM_PROVIDER = 'custom728'
CUSTOM_MODEL_A = 'model-a-728'
CUSTOM_MODEL_C = 'model-c-728'
DECOY_PROVIDER = 'decoy728'
EXT_PROVIDER = 'ext728'
EXT_MODEL = 'ext-model-728'

DECLARED_KEY_ENV = 'VERIFY728_DECLARED_API_KEY'
UNDECLARED_SECRET_ENV = 'VERIFY728_UNDECLARED_SECRET'
STALE_DSH_ENV = 'DSH_STALE_SECRET'
OVERRIDE_KEY_ENV = 'VERIFY728_OVERRIDE_KEY'

DECLARED_TOKEN = 'mock-token-728-declared'
UNDECLARED_SECRET = 'mock-secret-728-undeclared'
STALE_DSH_SECRET = 'mock-stale-dsh-728'
STORED_TOKEN = 'mock-token-728-stored'
OVERRIDE_TOKEN = 'mock-token-728-env-override'
DECOY_TOKEN = 'mock-token-728-decoy'

ALL_SYNTHETIC_SECRETS = (
    DECLARED_TOKEN,
    UNDECLARED_SECRET,
    STALE_DSH_SECRET,
    STORED_TOKEN,
    OVERRIDE_TOKEN,
    DECOY_TOKEN,
)

FAILED = [0]


def say(ok: bool, text: str) -> bool:
    """Emit one PASS/FAIL check line and track aggregate failure."""
    print(('PASS ' if ok else 'FAIL ') + text, flush=True)
    if not ok:
        FAILED[0] = 1
    return ok


def fact(text: str) -> None:
    """Emit one FACT diagnostic line."""
    print('FACT ' + text, flush=True)


def one_line(text: object, limit: int = 300) -> str:
    """Collapse whitespace and bound a diagnostic snippet."""
    return ' '.join(str(text).split())[:limit]


def run(
    argv: list[object],
    cwd: Path | str,
    *,
    timeout: int = 180,
    stdin: str | None = None,
    env: dict[str, str] | None = None,
) -> tuple[int, str, str]:
    """Run a child command and return (returncode, stdout, stderr)."""
    done = subprocess.run(
        [str(a) for a in argv],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        input=stdin,
    )
    return done.returncode, done.stdout, done.stderr


def clean_host_env(**extra: str) -> dict[str, str]:
    """Return os.environ stripped of GraphTraj/graftling/Antigravity/DSH markers."""
    kept = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith(('GRAFTLING_', 'GRAPHTRAJ_', 'ANTIGRAVITY_', 'DSH_'))
    }
    kept.update(extra)
    return kept


def git(cwd: Path, *arguments: str) -> str:
    """Run git with synthetic local identity."""
    code, out, err = run(
        ['git', '-c', 'user.name=verify-728', '-c', 'user.email=verify-728@invalid', *arguments],
        cwd,
    )
    if code:
        raise SystemExit(f'git {" ".join(arguments)}: {err.strip()}')
    return out.strip()


def listing(directory: Path) -> list[str]:
    """Snapshot file kinds, sizes and hashes under ``directory`` for unchanged-on-disk checks."""
    rows: list[str] = []
    for path in sorted(Path(directory).rglob('*')):
        if path.is_symlink():
            rows.append(f'{path.relative_to(directory)} link')
        elif path.is_file():
            digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
            rows.append(f'{path.relative_to(directory)} {path.stat().st_size} {digest}')
        else:
            rows.append(f'{path.relative_to(directory)} dir')
    return rows


def write_auth_0600(path: Path, payload: dict[str, object]) -> None:
    """Create a 0600 regular auth.json file without following symlinks."""
    path.unlink(missing_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
        json.dump(payload, stream)


def on_disk(root: Path, name: str) -> list[str]:
    """List remaining projected auth or lock files under ``root``."""
    return sorted(
        str(path)
        for path in Path(root).rglob(name)
        if path.parent.name == 'agent' or name.endswith('.lock')
    )


def policies(root: Path) -> list[tuple[Path, dict]]:
    """Read every ``pi-policy.json`` written under ``root``."""
    found: list[tuple[Path, dict]] = []
    for path in sorted(Path(root).rglob('pi-policy.json')):
        try:
            found.append((path, json.loads(path.read_text(encoding='utf-8'))))
        except (OSError, ValueError):
            pass
    return found


def scan_for_secrets(root: Path, *needles: str) -> dict[str, list[str]]:
    """Return files under ``root`` containing any secret or error needle."""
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


def task_body(task_id: str, title: str, role_name: str) -> str:
    """Build a valid schema-v2 Task body for isolated verification projects."""
    return (
        '---\n'
        'difficulty: low\n'
        'difficulty_reason: 728 probe\n'
        'execution_budget:\n'
        '  estimated_minutes:\n'
        '    total: 15\n'
        '  estimation_note: 728 probe\n'
        '  planned_sessions:\n'
        f'    {role_name}: 1\n'
        '  correction_rounds: 0\n'
        '  on_exceed: Notify the caller\n'
        '---\n'
        f'# {title}\n\n'
        f'728 isolated probe Task {task_id}.\n'
    )


# -------------------------------------------------------------------------------------- loopback OpenAI-compatible mock
class LoopbackMock:
    """Loopback OpenAI-compatible SSE server with labeled auth tracking and optional env-probe tool call."""

    def __init__(
        self,
        evidence: Path,
        expected_tokens: dict[str, str],
        *,
        inspect_env_tool: bool = False,
        hold_seconds: float = 1.2,
    ) -> None:
        self.evidence = Path(evidence)
        self.expected_tokens = dict(expected_tokens)
        self.inspect_env_tool = inspect_env_tool
        self.hold_seconds = hold_seconds
        self.requests: list[dict] = []
        self.env_probe: dict | None = None
        mock = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *args: object) -> None:
                return

            def do_GET(self) -> None:
                body = json.dumps({'object': 'list', 'data': [{'id': MOCK_MODEL, 'object': 'model'}]}).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self) -> None:
                raw = self.rfile.read(int(self.headers.get('Content-Length') or 0))
                try:
                    request = json.loads(raw or b'{}')
                except ValueError:
                    request = {}
                messages = request.get('messages') or []
                text = json.dumps(messages)
                markers = re.findall(r'(ITEM1|SCHEMEA|SCHEMEC)-728', text)
                marker = markers[-1] if markers else 'PROBE'
                header = self.headers.get('Authorization') or ''
                label = mock.expected_tokens.get(header, 'other' if header else 'none')

                # Inspect tool reply for ENVPROBE728 JSON booleans (no secret values).
                has_tool_reply = False
                for msg in messages:
                    if isinstance(msg, dict) and msg.get('role') == 'tool':
                        has_tool_reply = True
                        content = msg.get('content')
                        tool_text = content if isinstance(content, str) else json.dumps(content)
                        match = re.search(r'ENVPROBE728\s+(\{[^}]+\})', tool_text)
                        if match:
                            try:
                                mock.env_probe = json.loads(match.group(1))
                            except ValueError:
                                pass

                record = {
                    'path': self.path,
                    'marker': marker,
                    'authorization': label,
                    'stream': bool(request.get('stream')),
                    'model': request.get('model'),
                    'has_tool_reply': has_tool_reply,
                }
                mock.requests.append(record)
                # Never write raw Authorization header or tokens to evidence.
                (mock.evidence / f'mock-request-{len(mock.requests)}.json').write_text(
                    json.dumps({'record': record, 'message_count': len(messages)}, indent=1),
                    encoding='utf-8',
                )
                if mock.hold_seconds > 0:
                    time.sleep(mock.hold_seconds)

                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.send_header('Cache-Control', 'no-cache')
                self.send_header('Connection', 'close')
                self.end_headers()

                if mock.inspect_env_tool and not has_tool_reply:
                    probe_cmd = (
                        f'[ -n "${{{DECLARED_KEY_ENV}:-}}" ] && d=true || d=false; '
                        f'[ -n "${{{UNDECLARED_SECRET_ENV}:-}}" ] && u=true || u=false; '
                        f'[ -n "${{{STALE_DSH_ENV}:-}}" ] && s=true || s=false; '
                        'printf \'ENVPROBE728 {"declared":%s,"undeclared":%s,"dshStale":%s}\\n\' "$d" "$u" "$s"'
                    )
                    tool_args = json.dumps({'command': probe_cmd})
                    first_chunk = {
                        'id': 'chatcmpl-728-tool',
                        'object': 'chat.completion.chunk',
                        'created': int(time.time()),
                        'model': request.get('model') or MOCK_MODEL,
                        'choices': [{
                            'index': 0,
                            'delta': {
                                'role': 'assistant',
                                'content': None,
                                'tool_calls': [{
                                    'index': 0,
                                    'id': 'call_env_728',
                                    'type': 'function',
                                    'function': {'name': 'bash', 'arguments': tool_args},
                                }],
                            },
                            'finish_reason': None,
                        }],
                    }
                    end_chunk = {
                        'id': 'chatcmpl-728-tool',
                        'object': 'chat.completion.chunk',
                        'created': int(time.time()),
                        'model': request.get('model') or MOCK_MODEL,
                        'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'tool_calls'}],
                    }
                    for chunk in (first_chunk, end_chunk):
                        self.wfile.write(f'data: {json.dumps(chunk)}\n\n'.encode())
                else:
                    reply = f'{marker}-728 MOCK-REPLY'
                    for index, delta in enumerate(({'role': 'assistant', 'content': reply}, {})):
                        chunk = {
                            'id': 'chatcmpl-728',
                            'object': 'chat.completion.chunk',
                            'created': int(time.time()),
                            'model': request.get('model') or MOCK_MODEL,
                            'choices': [{'index': 0, 'delta': delta, 'finish_reason': 'stop' if index else None}],
                        }
                        self.wfile.write(f'data: {json.dumps(chunk)}\n\n'.encode())

                usage = {
                    'id': 'chatcmpl-728',
                    'object': 'chat.completion.chunk',
                    'created': int(time.time()),
                    'model': request.get('model') or MOCK_MODEL,
                    'choices': [],
                    'usage': {'prompt_tokens': 12, 'completion_tokens': 6, 'total_tokens': 18},
                }
                self.wfile.write(f'data: {json.dumps(usage)}\n\ndata: [DONE]\n\n'.encode())
                self.wfile.flush()
                self.close_connection = True

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class ProjectionWatcher:
    """Poll a root for projected ``<native>/agent/auth.json`` and ``models.json`` while Pi runs."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.auth_seen: dict[str, dict] = {}
        self.models_seen: dict[str, dict] = {}
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _loop(self) -> None:
        while not self.stopping.is_set():
            for path in self.root.rglob('agent/auth.json'):
                try:
                    info = os.lstat(path)
                    is_link = stat.S_ISLNK(info.st_mode)
                    parsed = None if is_link else json.loads(path.read_text(encoding='utf-8'))
                    # Keep key names and $VAR references only; never store literal secret values.
                    summary = None
                    if isinstance(parsed, dict):
                        summary = {}
                        for prov, entry in parsed.items():
                            if isinstance(entry, dict):
                                key_val = entry.get('key')
                                ref = key_val if isinstance(key_val, str) and key_val.startswith('$') else '<redacted>'
                                summary[prov] = {'type': entry.get('type'), 'key_kind': ref}
                            else:
                                summary[prov] = {'type': type(entry).__name__}
                    self.auth_seen[str(path)] = {
                        'link': is_link,
                        'mode': oct(stat.S_IMODE(info.st_mode)),
                        'keys': sorted(parsed) if isinstance(parsed, dict) else None,
                        'summary': summary,
                    }
                except (OSError, ValueError):
                    continue
            for path in self.root.rglob('agent/models.json'):
                try:
                    info = os.lstat(path)
                    is_link = stat.S_ISLNK(info.st_mode)
                    if is_link:
                        continue
                    parsed = json.loads(path.read_text(encoding='utf-8'))
                    providers = parsed.get('providers') if isinstance(parsed, dict) else None
                    if isinstance(providers, dict):
                        self.models_seen[str(path)] = {
                            'providers': sorted(providers),
                            'entries': {
                                prov: {
                                    'baseUrl': entry.get('baseUrl'),
                                    'api': entry.get('api'),
                                    'has_apiKey': 'apiKey' in entry,
                                    'apiKey_value': (
                                        entry['apiKey']
                                        if isinstance(entry.get('apiKey'), str)
                                        and (entry['apiKey'].startswith('$') or entry['apiKey'] == 'local')
                                        else ('<redacted>' if 'apiKey' in entry else None)
                                    ),
                                }
                                for prov, entry in providers.items()
                                if isinstance(entry, dict)
                            },
                        }
                except (OSError, ValueError):
                    continue
            time.sleep(0.05)

    def stop(self) -> None:
        self.stopping.set()
        self.thread.join(5)


def init_project_repo(
    project: Path,
    gt: str,
    roles_doc: dict,
    *,
    register_task: bool = False,
    role_name: str = 'engineer',
    home: Path | None = None,
) -> bool:
    """Create an isolated single git repo with committed .graphtraj config and roles, plus setup."""
    from graphtraj.configuration.project_configuration import default_configuration_content
    from graphtraj.workspace.project_files import GRAPHTRAJ_IGNORE

    env = clean_host_env(HOME=str(home)) if home is not None else clean_host_env()
    project.mkdir(parents=True, exist_ok=True)
    git(project, 'init', '-q', '--initial-branch=main')
    (project / 'README.md').write_text('# 728 isolated verification repository\n', encoding='utf-8')
    (project / '.gitignore').write_text(MARK + '\n', encoding='utf-8')
    data = project / '.graphtraj'
    data.mkdir(exist_ok=True)
    config = yaml.safe_load(default_configuration_content(project, project)) or {}
    config.setdefault('task_graph', {})['exempt_tasks'] = ['1']
    (data / 'config.yml').write_text(yaml.safe_dump(config, sort_keys=False), encoding='utf-8')
    (data / 'roles.yml').write_text(yaml.safe_dump(roles_doc, sort_keys=False), encoding='utf-8')
    (data / '.gitignore').write_text(GRAPHTRAJ_IGNORE, encoding='utf-8')
    git(project, 'add', '.')
    git(project, 'commit', '-q', '-m', 'isolated 728 project')
    code, out, err = run([gt, 'setup'], project, stdin='y\n' * 4, env=env)
    ok = code == 0
    fact(f'setup in {project.name}: exit {code} ({one_line(out + err, 160)})')
    if register_task and ok:
        scratch = data / 'probe-728'
        scratch.mkdir(exist_ok=True)
        task_doc = {
            'task_id': '1',
            'task_name': 'probe-1',
            'source': 'local:728-1',
            'title': 'probe 1',
            'body': task_body('1', 'probe 1', role_name),
            'dependencies': [],
            'dependency_artifacts': {},
            'schema_version': 2,
            'parent_id': None,
            'disposition': 'active',
            'replaced_by': [],
            'retirement_reason': None,
        }
        (scratch / 'task-1.yml').write_text(yaml.safe_dump(task_doc, sort_keys=False), encoding='utf-8')
        c1, o1, e1 = run([gt, 'task', 'register', '--task-file', scratch / 'task-1.yml'], project, env=env)
        (scratch / 'evidence.md').write_text('728 probe.\n', encoding='utf-8')
        state_doc = {
            'task_id': '1',
            'status': 'ready',
            'active_team_ordinal': None,
            'worktree': None,
            'branch': None,
            'current_candidate': None,
            'caused_by_event_ids': [],
            'evidence_refs': ['.graphtraj/probe-728/evidence.md'],
        }
        (scratch / 'state-1.yml').write_text(yaml.safe_dump(state_doc, sort_keys=False), encoding='utf-8')
        c2, o2, e2 = run([gt, 'task', 'update', '--state-file', scratch / 'state-1.yml'], project, env=env)
        ok = ok and c1 == 0 and c2 == 0
        fact(f'task register/ready: exits {c1}/{c2} ({one_line(o1 + e1 + o2 + e2, 160)})')
    return ok


def write_isolated_connections(iso_home: Path, catalog: dict) -> Path:
    """Write an isolated ``<iso_home>/.graphtraj/connections.yml`` (never touches user ~/.graphtraj)."""
    path = iso_home / '.graphtraj' / 'connections.yml'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(catalog, sort_keys=False), encoding='utf-8')
    return path


# --------------------------------------------------------------------------------------------------------------- item 1
def item1(
    dsh_dir: str,
    evidence_dir: str,
    rt_python: str,
    gt: str,
    sandbox_python: str,
    sandbox_path: str,
    local_binding: str,
) -> int:
    """#659 Bug 1: DSH 0.3 Main MCP env passthrough + Worker subprocess isolation."""
    base = Path(dsh_dir).resolve()
    evidence = Path(evidence_dir)
    evidence.mkdir(parents=True, exist_ok=True)
    node = shutil.which('node', path=sandbox_path) or shutil.which('node')
    dsh = shutil.which('dsh')
    if not say(bool(node and dsh), f'real node and dsh binaries found (node={bool(node)}, dsh={bool(dsh)})'):
        return 1

    # 1. Generate real main_entry patch via installed RT.
    patch_file = base / 'graphtraj-main.yml'
    code, out, err = run(
        [rt_python, '-I', '-m', 'graphtraj.runtimes.dsh.main_entry', 'patch', '--write', str(patch_file)],
        base,
        env=clean_host_env(),
    )
    say(code == 0 and patch_file.is_file(), f'main_entry patch generated ({one_line(out + err, 160)})')
    if code != 0:
        return 1
    patch_doc = yaml.safe_load(patch_file.read_text(encoding='utf-8'))
    row = patch_doc[0]['insert'][0]
    tool_mjs = row['name']
    patch_python = row['config']['python']
    say(
        row['id'] == 'graphtraj-main' and tool_mjs.endswith('graphtraj/runtimes/dsh/tool.mjs')
        and Path(tool_mjs).is_file() and patch_python == str(Path(rt_python).absolute()),
        f'patch targets installed tool.mjs and RT python ({row["id"]})',
    )

    # 2. Start loopback OpenAI-compatible mock server expecting DECLARED_TOKEN and probing Worker env.
    try:
        mock = LoopbackMock(
            evidence,
            {f'Bearer {DECLARED_TOKEN}': 'declared', f'Bearer {UNDECLARED_SECRET}': 'undeclared'},
            inspect_env_tool=True,
            hold_seconds=0.3,
        )
    except OSError as error:
        say(False, f'loopback mock server failed to bind 127.0.0.1 ({type(error).__name__}: {error})')
        return 1

    try:
        project = base / 'item1-project'
        iso_home = base / 'item1-home'
        for directory in (project, iso_home):
            if directory.exists():
                shutil.rmtree(directory)
        agent_dir = base / 'item1-pi-agent'
        agent_dir.mkdir(parents=True, exist_ok=True)
        write_isolated_connections(iso_home, {
            'version': 1,
            'runtimes': {
                'pi-item1': {
                    'runtime': 'pi',
                    'home': str(agent_dir),
                    'providers': {
                        MOCK_PROVIDER: {
                            'base_url': f'http://127.0.0.1:{mock.port}/v1',
                            'api': 'openai-completions',
                            'api_key_env': DECLARED_KEY_ENV,
                            'models': {
                                'default': {'id': MOCK_MODEL, 'source': 'manual'},
                            },
                        },
                    },
                },
            },
        })
        pi_cfg: dict[str, object] = {
            'sandbox_python': sandbox_python,
            'sandbox_path': sandbox_path,
        }
        if local_binding == '1':
            pi_cfg['allow_local_binding'] = True
        roles_doc = {
            'roles': {
                ROLE_GROUP: {
                    'engineer': {
                        'connection': f'pi-item1/{MOCK_PROVIDER}/default',
                        'worktree_access': 'read',
                        'pi': pi_cfg,
                    },
                },
            },
            'role_tree': {f'{ROLE_GROUP}.engineer': {}},
        }
        ok_init = init_project_repo(project, gt, roles_doc, home=iso_home)
        say(ok_init, 'isolated DSH Main project initialized with Pi Worker role declaring api_key_env')
        if not ok_init:
            return 1

        # 3. Verify DSH 0.3 scrubbedParentEnv() strips the credentials and DSH_* by default.
        dsh_real = str(Path(dsh).resolve())
        scrub_script = r'''
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';
const [dshReal, toolPath] = process.argv.slice(1);
const req = createRequire(dshReal);
const { scrubbedParentEnv } = await import(pathToFileURL(req.resolve('@deepseek-ai/dsh-subprocess')).href);
const plugin = await import(pathToFileURL(toolPath).href);
const scrubbed = scrubbedParentEnv();
const mcpEnv = plugin.mainMcpEnvironment({
  session: { id: 'dsh-main-728', header: { version: 4, id: 'dsh-main-728', createdAt: 1, isSeeded: false, cwd: process.cwd() } },
});
console.log(JSON.stringify({
  scrubbedCheck: {
    declaredStripped: !('VERIFY728_DECLARED_API_KEY' in scrubbed),
    undeclaredStripped: !('VERIFY728_UNDECLARED_SECRET' in scrubbed),
    dshStaleStripped: !('DSH_STALE_SECRET' in scrubbed),
  },
  envCheck: {
    declaredPresent: 'VERIFY728_DECLARED_API_KEY' in mcpEnv,
    staleDshKeys: Object.keys(mcpEnv).filter(k => k.toUpperCase().startsWith('DSH_')).sort(),
    dshSessionId: mcpEnv.DSH_SESSION_ID,
    dshAgentSource: mcpEnv.DSH_AGENT_SOURCE,
  },
}));
'''
        probe_env = clean_host_env(**{
            'HOME': str(iso_home),
            DECLARED_KEY_ENV: DECLARED_TOKEN,
            UNDECLARED_SECRET_ENV: UNDECLARED_SECRET,
            STALE_DSH_ENV: STALE_DSH_SECRET,
            'GRAPHTRAJ_DSH_PACKAGE': dsh_real,
        })
        probe_env['PATH'] = os.pathsep.join((str(Path(rt_python).parent), sandbox_path, probe_env.get('PATH', '')))
        code, out, err = run(
            [node, '--input-type=module', '-e', scrub_script, dsh_real, tool_mjs],
            project,
            timeout=60,
            env=probe_env,
        )
        if not say(code == 0 and bool(out.strip()), f'DSH 0.3 scrubbedParentEnv check exited {code} ({one_line(err, 200)})'):
            return 1
        env_data = json.loads(out.strip().splitlines()[-1])
        sc = env_data['scrubbedCheck']
        say(
            sc['declaredStripped'] and sc['undeclaredStripped'] and sc['dshStaleStripped'],
            f'DSH 0.3 scrubbedParentEnv() strips credentials and DSH_* by default ({sc})',
        )
        ec = env_data['envCheck']
        say(
            ec['declaredPresent'] and ec['staleDshKeys'] == ['DSH_AGENT_SOURCE', 'DSH_SESSION_ID']
            and ec['dshSessionId'] == 'dsh-main-728' and ec['dshAgentSource'] == 'main',
            f'attachMain mainMcpEnvironment restores host api_key_env and strips stale DSH_* ({ec})',
        )

        # 4. Launch REAL DSH 0.3 web service with the generated main_entry patch plus a probe plugin
        #    that executes mcp__graphtraj__subagents inside real DSH (authentic caller_runtime() == 'dsh').
        from graftling.dsh.service import DshService

        result_file = evidence / 'item1-dsh-probe.json'
        result_file.unlink(missing_ok=True)
        probe_plugin = base / 'item1-dsh-probe.mjs'
        probe_plugin.write_text(
            r'''import { writeFileSync } from 'node:fs';
export const name = 'verify-728-probe';
export const inject = ['tools'];
export function apply(ctx, config) {
  let ran = false;
  const runProbe = async agent => {
    const controller = new AbortController();
    const out = {
      registeredTools: [],
      createResult: null,
      waitResult: null,
      retireResult: null,
      dispatchError: null,
    };
    const lookupTool = toolName =>
      agent.ctx.tools.get?.(toolName, agent)
      ?? agent.ctx.tools.registrations?.get?.(toolName, agent)
      ?? null;
    const listTools = () =>
      agent.ctx.tools.getAll?.(agent)
      ?? agent.ctx.tools.registrations?.getAll?.(agent)
      ?? [];
    const extractDoc = res => {
      if (res?.structuredContent && typeof res.structuredContent === 'object') {
        return res.structuredContent;
      }
      const text = (res?.content ?? []).filter(c => c.type === 'text').map(c => c.text).join('\n');
      try { return JSON.parse(text); } catch { return { raw: text }; }
    };
    try {
      let subagentsTool = null;
      for (let attempt = 0; attempt < 150; attempt += 1) {
        subagentsTool = lookupTool('mcp__graphtraj__subagents');
        if (subagentsTool) break;
        await new Promise(resolve => setTimeout(resolve, 200));
      }
      const all = listTools();
      out.registeredTools = all.map(t => t.name).filter(n => n.startsWith('mcp__graphtraj__')).sort();
      if (!subagentsTool) throw new Error(`missing mcp__graphtraj__subagents; got ${out.registeredTools.join(', ')}`);
      const runCtx = { signal: controller.signal, agent };
      const created = await subagentsTool.execute({
        action: 'execute',
        feature: 'create',
        arguments: {
          runtime: 'pi',
          configuration: config.roleConfig,
          workspace: config.workspace,
          instruction: 'Run any tool requested, then reply with ITEM1-728.',
        },
      }, runCtx);
      out.createResult = extractDoc(created);
      const agentRef = out.createResult?.agent ?? out.createResult?.result?.agent;
      if (agentRef) {
        const waited = await subagentsTool.execute({
          action: 'execute',
          feature: 'wait',
          arguments: { agent: agentRef, timeout_seconds: 240 },
        }, runCtx);
        out.waitResult = extractDoc(waited);
        const retired = await subagentsTool.execute({
          action: 'execute',
          feature: 'retire',
          arguments: { agent: agentRef },
        }, runCtx);
        out.retireResult = extractDoc(retired);
      }
    } catch (error) {
      out.dispatchError = `${error?.name || 'Error'}: ${error?.message || String(error)}`;
    } finally {
      writeFileSync(config.resultFile, JSON.stringify(out, null, 1), 'utf8');
    }
  };
  // DSH 0.3 dispatches agent/created serially and awaits listeners before session/create returns;
  // schedule runProbe asynchronously so tool.mjs finishes attachMain without deadlocking.
  ctx.on('agent/created', ({ agent }) => {
    if (ran) return;
    ran = true;
    setImmediate(() => {
      void runProbe(agent);
    });
  });
}
''',
            encoding='utf-8',
        )
        work_dir = project / 'work'
        work_dir.mkdir(parents=True, exist_ok=True)
        (work_dir / 'README.md').write_text('728 item1 worker workspace.\n', encoding='utf-8')
        combined_patch = base / 'item1-combined-patch.yml'
        combined_doc = [
            *patch_doc,
            {
                'insert': [{
                    'id': 'verify-728-probe',
                    'name': str(probe_plugin),
                    'config': {
                        'roleConfig': f'{ROLE_GROUP}.engineer',
                        'workspace': str(work_dir),
                        'resultFile': str(result_file),
                    },
                }],
            },
        ]
        combined_patch.write_text(yaml.safe_dump(combined_doc, sort_keys=False), encoding='utf-8')
        dsh_home = base / 'item1-dsh-home'
        if dsh_home.exists():
            shutil.rmtree(dsh_home)
        dsh_home.mkdir(parents=True)
        dsh_env = clean_host_env(**{
            'HOME': str(iso_home),
            'DSH_HOME': str(dsh_home),
            DECLARED_KEY_ENV: DECLARED_TOKEN,
            UNDECLARED_SECRET_ENV: UNDECLARED_SECRET,
            STALE_DSH_ENV: STALE_DSH_SECRET,
        })
        dsh_env['PATH'] = os.pathsep.join((str(Path(rt_python).parent), sandbox_path, dsh_env.get('PATH', '')))
        service = DshService(dsh, project, dsh_env, profile_patch=combined_patch)
        service_error: str | None = None
        try:
            service.start()
            created_session = service.rpc('session/create', {'cwd': str(project)})
            fact(f'real DSH 0.3 session created: {created_session.get("sessionId")}')
            deadline = time.monotonic() + 300.0
            while not result_file.is_file() and time.monotonic() < deadline:
                time.sleep(0.2)
        except Exception as error:
            service_error = f'{type(error).__name__}: {error}'
        finally:
            service.close()

        if service_error is not None or not result_file.is_file():
            diag = {
                'serviceError': service_error,
                'resultFileWritten': result_file.is_file(),
                'probeResult': json.loads(result_file.read_text(encoding='utf-8')) if result_file.is_file() else None,
            }
            (evidence / 'item1-dsh-diagnostic.json').write_text(json.dumps(diag, indent=1), encoding='utf-8')
            say(False, f'real DSH 0.3 Main probe completed and wrote result (serviceError={one_line(service_error, 180)})')
            return 1
        say(True, 'real DSH 0.3 Main probe completed and wrote result')
        data = json.loads(result_file.read_text(encoding='utf-8'))
        say(
            'mcp__graphtraj__subagents' in data['registeredTools'] and 'mcp__graphtraj__tasks' in data['registeredTools'],
            f'real DSH 0.3 dsh-mcp-client started graphtraj.interfaces.mcp ({data["registeredTools"]})',
        )
        create_doc = data.get('createResult') or {}
        create_inner = create_doc.get('result') if isinstance(create_doc.get('result'), dict) else create_doc
        agent_ref = create_doc.get('agent') or create_inner.get('agent')
        say(
            data['dispatchError'] is None and bool(agent_ref),
            f'graphtraj.interfaces.mcp dispatched Worker via host api_key_env (error={data["dispatchError"]}; '
            f'agent={agent_ref})',
        )
        wait_doc = data.get('waitResult') or {}
        wait_inner = wait_doc.get('result') if isinstance(wait_doc.get('result'), dict) else wait_doc
        last = wait_inner.get('last_result') or {}
        reply = last.get('last_message') or ''
        say(
            last.get('outcome') == 'completed' and 'ITEM1-728' in reply,
            f'Worker completed turn with ITEM1-728 (outcome={last.get("outcome")}; reply={one_line(reply, 80)!r}; '
            f'error={one_line(last.get("error"), 180)})',
        )
        say(
            bool(mock.requests) and all(r['authorization'] == 'declared' for r in mock.requests),
            f'loopback server received {len(mock.requests)} request(s) authenticated with declared api_key_env '
            f'({[r["authorization"] for r in mock.requests]})',
        )
        say(
            mock.env_probe == {'declared': True, 'undeclared': False, 'dshStale': False},
            f'Worker subprocess inherited declared api_key_env and NOT undeclared secret or stale DSH_* '
            f'(probe={mock.env_probe})',
        )
        hits = scan_for_secrets(evidence, *ALL_SYNTHETIC_SECRETS)
        leaked = {k: v for k, v in hits.items() if v}
        say(not leaked, f'no synthetic secret value leaked into item1 evidence ({list(leaked.values()) or "none"})')
    finally:
        mock.close()
    return FAILED[0]


# --------------------------------------------------------------------------------------------------------------- item 2
def _run_pi_role_check(
    *,
    label: str,
    project: Path,
    agent_dir: Path,
    role_config: str,
    marker: str,
    expected_auth: str,
    expect_api_key_in_models: str | None,
    expect_auth_key_kind: str,
    mock: LoopbackMock,
    evidence: Path,
    extra_env: dict[str, str] | None = None,
) -> None:
    """Run one Pi role through GraphTrajAgents and verify projection, auth, policy, and cleanup."""
    from graftling import Binding, Caller
    from graphtraj.interfaces.agents import GraphTrajAgents, swarm_root

    sroot = swarm_root(project)
    work_dir = project / 'work'
    work_dir.mkdir(parents=True, exist_ok=True)
    (work_dir / 'README.md').write_text('728 item2 worker workspace.\n', encoding='utf-8')
    source_auth = agent_dir / 'auth.json'
    before_listing = listing(agent_dir)
    sent_before = len(mock.requests)
    watcher = ProjectionWatcher(sroot)
    saved_env: dict[str, str | None] = {}
    if extra_env:
        for key, value in extra_env.items():
            saved_env[key] = os.environ.get(key)
            os.environ[key] = value
    agent_ref = None
    try:
        agents = GraphTrajAgents(project, project)
        binding = Binding(Caller(host='verify-728', agent=None))
        started = time.time()
        created = agents.operate(
            'create',
            {
                'runtime': 'pi',
                'configuration': role_config,
                'workspace': str(work_dir),
                'instruction': f'Reply with exactly one line: {marker} and nothing else. Use no tool.',
            },
            binding,
        )
        say(not created.failed and bool(created.agent),
            f'{label}: create succeeded ({one_line(created.result, 200)})')
        agent_ref = created.agent
        if not agent_ref:
            return
        waited = agents.operate('wait', {'agent': agent_ref, 'timeout_seconds': 300}, binding)
        result = waited.result
        (evidence / f'{label}-wait.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
        last = result.get('last_result') or {}
        reply = last.get('last_message') or ''
        say(
            not waited.failed and last.get('outcome') == 'completed' and marker in reply,
            f'{label}: Pi + srt completed first turn with {marker} ({time.time() - started:.0f} s; '
            f'outcome={last.get("outcome")}; reply={one_line(reply, 80)!r}; error={one_line(last.get("error"), 200)})',
        )
        mine = mock.requests[sent_before:]
        say(
            bool(mine) and all(r['authorization'] == expected_auth for r in mine),
            f'{label}: loopback server got {len(mine)} request(s) with expected auth {expected_auth!r} '
            f'({[r["authorization"] for r in mine]})',
        )
        auth_seen = {p: v for p, v in watcher.auth_seen.items() if agent_ref in p}
        models_seen = {p: v for p, v in watcher.models_seen.items() if agent_ref in p}
        (evidence / f'{label}-projection.json').write_text(
            json.dumps({'auth': auth_seen, 'models': models_seen}, indent=1),
            encoding='utf-8',
        )
        auth_ok = bool(auth_seen) and all(
            not info['link'] and info['mode'] == '0o600' and info['keys'] == [CUSTOM_PROVIDER]
            and (info['summary'] or {}).get(CUSTOM_PROVIDER, {}).get('key_kind') == expect_auth_key_kind
            for info in auth_seen.values()
        )
        say(
            auth_ok,
            f'{label}: projected <native>/agent/auth.json was 0600 regular file with only [{CUSTOM_PROVIDER}] '
            f'({one_line(list(auth_seen.values()), 200)})',
        )
        models_ok = bool(models_seen) and all(
            info['providers'] == [CUSTOM_PROVIDER]
            and (
                (expect_api_key_in_models is None and not info['entries'][CUSTOM_PROVIDER]['has_apiKey'])
                or (expect_api_key_in_models is not None
                    and info['entries'][CUSTOM_PROVIDER]['apiKey_value'] == expect_api_key_in_models)
            )
            for info in models_seen.values()
        )
        say(
            models_ok,
            f'{label}: projected models.json kept real provider {CUSTOM_PROVIDER!r} (never graphtraj-role) '
            f'with expected apiKey={expect_api_key_in_models!r} ({one_line(list(models_seen.values()), 220)})',
        )
        left = on_disk(sroot, 'auth.json') + on_disk(sroot, 'auth.json.lock')
        say(not left, f'{label}: after exit no <native>/agent/auth.json or auth.json.lock remains ({left or "none"})')
        found_policies = [(p, d) for p, d in policies(sroot) if agent_ref in str(p)]
        say(bool(found_policies), f'{label}: pi-policy.json written ({len(found_policies)})')
        for _, policy in found_policies[-1:]:
            (evidence / f'{label}-pi-policy.json').write_text(json.dumps(policy, indent=1), encoding='utf-8')
            fs = policy.get('filesystem') or {}
            allow = [Path(p) for p in fs.get('allowRead') or []]
            exposed = [str(p) for p in allow if source_auth == p or source_auth.is_relative_to(p)]
            say(
                not exposed and str(agent_dir) in (fs.get('denyRead') or [])
                and str(agent_dir) in (fs.get('denyWrite') or []),
                f'{label}: host agent_dir in denyRead/denyWrite and host auth.json never granted ({exposed or "none"})',
            )
            domains = (policy.get('network') or {}).get('allowedDomains') or []
            say('127.0.0.1' in domains, f'{label}: srt allowedDomains permits base_url host 127.0.0.1 ({domains})')
        say(before_listing == listing(agent_dir), f'{label}: host agent_dir byte-for-byte unchanged')
        if agent_ref:
            agents.operate('retire', {'agent': agent_ref}, binding)
    finally:
        watcher.stop()
        for key, previous in saved_env.items():
            if previous is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = previous


def item2(
    pi_dir: str,
    evidence_dir: str,
    gt: str,
    sandbox_python: str,
    sandbox_path: str,
    local_binding: str,
) -> int:
    """#659 Bug 2 (Scheme A + C) and unknown/extension provider without base_url."""
    base = Path(pi_dir).resolve()
    evidence = Path(evidence_dir)
    evidence.mkdir(parents=True, exist_ok=True)
    try:
        mock = LoopbackMock(
            evidence,
            {
                f'Bearer {STORED_TOKEN}': 'stored',
                f'Bearer {OVERRIDE_TOKEN}': 'env-override',
                f'Bearer {DECOY_TOKEN}': 'decoy',
                'Bearer local': 'local-placeholder',
            },
            inspect_env_tool=False,
            hold_seconds=1.2,
        )
    except OSError as error:
        say(False, f'loopback mock server failed to bind 127.0.0.1 ({type(error).__name__}: {error})')
        return 1

    try:
        agent_dir = base / 'agent'
        agent_dir.mkdir(parents=True, exist_ok=True)
        # Host auth.json has custom728 + decoy728; no models.json entry for custom728 or ext728.
        write_auth_0600(
            agent_dir / 'auth.json',
            {
                CUSTOM_PROVIDER: {'type': 'api_key', 'key': STORED_TOKEN},
                DECOY_PROVIDER: {'type': 'api_key', 'key': DECOY_TOKEN},
            },
        )
        project = base / 'project'
        iso_home = base / 'home'
        for directory in (project, iso_home):
            if directory.exists():
                shutil.rmtree(directory)
        write_isolated_connections(iso_home, {
            'version': 1,
            'runtimes': {
                'pi-scheme-a': {
                    'runtime': 'pi',
                    'home': str(agent_dir),
                    'providers': {
                        CUSTOM_PROVIDER: {
                            'base_url': f'http://127.0.0.1:{mock.port}/v1',
                            'api': 'openai-completions',
                            'models': {'model-a': {'id': CUSTOM_MODEL_A, 'source': 'manual'}},
                        },
                    },
                },
                'pi-scheme-c': {
                    'runtime': 'pi',
                    'home': str(agent_dir),
                    'providers': {
                        CUSTOM_PROVIDER: {
                            'base_url': f'http://127.0.0.1:{mock.port}/v1',
                            'api': 'openai-completions',
                            'api_key_env': OVERRIDE_KEY_ENV,
                            'models': {'model-c': {'id': CUSTOM_MODEL_C, 'source': 'manual'}},
                        },
                    },
                },
            },
        })
        pi_cfg: dict[str, object] = {
            'sandbox_python': sandbox_python,
            'sandbox_path': sandbox_path,
        }
        if local_binding == '1':
            pi_cfg['allow_local_binding'] = True
        pi_ext_cfg = {**pi_cfg, 'agent_dir': str(agent_dir)}
        roles_doc = {
            'roles': {
                ROLE_GROUP: {
                    'scheme_a': {
                        'connection': f'pi-scheme-a/{CUSTOM_PROVIDER}/model-a',
                        'worktree_access': 'read',
                        'pi': pi_cfg,
                    },
                    'scheme_c': {
                        'connection': f'pi-scheme-c/{CUSTOM_PROVIDER}/model-c',
                        'worktree_access': 'read',
                        'pi': pi_cfg,
                    },
                    'ext_no_url': {
                        'runtime': 'pi',
                        'model': f'{EXT_PROVIDER}/{EXT_MODEL}',
                        'reports': ['engineer.md'],
                        'worktree_access': 'read',
                        'pi': pi_ext_cfg,
                    },
                },
            },
            'role_tree': {
                f'{ROLE_GROUP}.scheme_a': {},
                f'{ROLE_GROUP}.scheme_c': {},
                f'{ROLE_GROUP}.ext_no_url': {},
            },
        }
        ok_init = init_project_repo(project, gt, roles_doc, register_task=True, role_name='ext_no_url', home=iso_home)
        say(ok_init, 'isolated Pi project initialized with Scheme A, Scheme C, and ext_no_url roles')
        if not ok_init:
            return 1

        # (a) Scheme A: base_url + api, no api_key_env -> stored login projected, real provider kept, no apiKey='local'.
        _run_pi_role_check(
            label='scheme-a',
            project=project,
            agent_dir=agent_dir,
            role_config=f'{ROLE_GROUP}.scheme_a',
            marker='SCHEMEA-728',
            expected_auth='stored',
            expect_api_key_in_models=None,
            expect_auth_key_kind='<redacted>',
            mock=mock,
            evidence=evidence,
            extra_env={'HOME': str(iso_home)},
        )

        # (b) Scheme C: base_url + api + api_key_env -> env var overrides stored login for the same provider.
        _run_pi_role_check(
            label='scheme-c',
            project=project,
            agent_dir=agent_dir,
            role_config=f'{ROLE_GROUP}.scheme_c',
            marker='SCHEMEC-728',
            expected_auth='env-override',
            expect_api_key_in_models='$' + OVERRIDE_KEY_ENV,
            expect_auth_key_kind='$' + OVERRIDE_KEY_ENV,
            mock=mock,
            evidence=evidence,
            extra_env={'HOME': str(iso_home), OVERRIDE_KEY_ENV: OVERRIDE_TOKEN},
        )

        # (c) Unknown/extension provider without base_url -> actionable secret-free ROLE_CONFIG_UNSUPPORTED.
        swarm_file = evidence / 'ext-no-url-swarm.yml'
        swarm_file.write_text(
            yaml.safe_dump({
                'tasks': [{
                    'task_id': '1',
                    'task_name': 'probe-1',
                    'role': f'{ROLE_GROUP}.ext_no_url',
                    'instruction': 'Reply with EXT-728.',
                }],
            }, sort_keys=False),
            encoding='utf-8',
        )
        code, out, err = run(
            [gt, 'delivery', '--swarm-input', swarm_file],
            project,
            timeout=300,
            env=clean_host_env(HOME=str(iso_home)),
        )
        text = out + err
        (evidence / 'ext-no-url-output.txt').write_text(text, encoding='utf-8')
        collapsed = ' '.join(text.split())
        fact(f'ext-no-url swarm exit {code}: {collapsed[:500]}')
        say(
            f"'{EXT_PROVIDER}/{EXT_MODEL}'" in collapsed
            and 'api_key_env' in collapsed
            and 'base_url' in collapsed
            and '--no-extensions' in collapsed,
            f'ext-no-url: diagnosis names {EXT_PROVIDER}/{EXT_MODEL}, stored login/api_key_env, '
            '--no-extensions, and base_url + api',
        )
        say(
            'did not expose a supported native destination' not in collapsed,
            'ext-no-url: generic native-destination fallback is not returned',
        )
        try:
            failed = [t for t in (yaml.safe_load(out) or {}).get('tasks') or [] if t.get('launch_status') == 'failed']
        except yaml.YAMLError:
            failed = []
        codes = [(t.get('error') or {}).get('code') for t in failed]
        say(
            code != 0 and len(failed) == 1 and codes[0] in ('invalid-config', 'ROLE_CONFIG_UNSUPPORTED'),
            f'ext-no-url: delivery exited {code} with role configuration error ({codes})',
        )
        hits = scan_for_secrets(evidence, *ALL_SYNTHETIC_SECRETS)
        leaked = {k: v for k, v in hits.items() if v}
        say(not leaked, f'no synthetic secret value leaked into item2 evidence ({list(leaked.values()) or "none"})')
    finally:
        mock.close()
    return FAILED[0]


def item2_real(
    base_dir: str,
    evidence_dir: str,
    sandbox_python: str,
    sandbox_path: str,
    real_model: str,
    real_url: str,
    real_api: str,
    real_agent_dir: str,
    real_key_env: str,
) -> int:
    """Optional real custom-endpoint Pi + srt check (100% env-parameterized, zero repo literals)."""
    from graftling import AgentControl, Binding, Caller
    from graftling.pi.host import pi_child_driver

    base = Path(base_dir).resolve()
    evidence = Path(evidence_dir)
    evidence.mkdir(parents=True, exist_ok=True)
    provider, sep, model = real_model.partition('/')
    if not say(bool(provider and sep and model), 'item2-real model formatted as <provider>/<model>'):
        return 1
    agent = Path(real_agent_dir).expanduser().resolve()
    root, work = base / 'data', base / 'work'
    for directory in (root, work):
        directory.mkdir(parents=True, exist_ok=True)
    (work / 'README.md').write_text('728 optional real endpoint check.\n', encoding='utf-8')
    before = listing(agent)
    settings: dict[str, object] = {
        'provider': provider,
        'model': model,
        'base_url': real_url,
        'provider_api': real_api,
        'agent_dir': str(agent),
        'sandbox_python': sandbox_python,
        'sandbox_path': sandbox_path,
        'worktree_access': 'read',
    }
    if real_key_env:
        settings['api_key_env'] = real_key_env
    watcher = ProjectionWatcher(root)
    agent_ref = None
    try:
        driver = pi_child_driver(settings, work, root)
        control = AgentControl(root, {'pi': driver})
        caller = Caller(host='verify-728', agent=None)
        outcome = control.create('pi', 'Reply with exactly one line: REAL-728 and nothing else. Use no tool.',
                                 Binding(caller), name='c728-real')
        agent_ref = outcome.agent
        waited = control.wait(agent_ref, caller, 600)
        result = waited.result
        (evidence / 'item2-real-wait.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
        last = result.get('last_result') or {}
        reply = last.get('last_message') or ''
        say(
            not waited.failed and last.get('outcome') == 'completed' and 'REAL-728' in reply,
            f'item2-real completed with REAL-728 (outcome={last.get("outcome")}; reply={one_line(reply, 80)!r})',
        )
        left = on_disk(root, 'auth.json') + on_disk(root, 'auth.json.lock')
        say(not left, f'item2-real cleaned up auth.json and .lock ({left or "none"})')
        say(before == listing(agent), 'item2-real host agent_dir unchanged')
        if agent_ref:
            control.retire(agent_ref, caller)
    finally:
        watcher.stop()
    return FAILED[0]


# --------------------------------------------------------------------------------------------------------------- item 3
def item3(dsh_dir: str, evidence_dir: str, rt_python: str) -> int:
    """#660: DSH 0.3 entry() failure diagnostics/AbortError and session-checkpoint-policy flush resilience."""
    import graphtraj

    base = Path(dsh_dir).resolve()
    evidence = Path(evidence_dir)
    evidence.mkdir(parents=True, exist_ok=True)
    node = shutil.which('node')
    dsh = shutil.which('dsh')
    if not say(bool(node and dsh), f'real node and dsh binaries found (node={bool(node)}, dsh={bool(dsh)})'):
        return 1

    dsh_pkg_dir = Path(graphtraj.__file__).resolve().parent / 'runtimes' / 'dsh'
    tool_mjs = dsh_pkg_dir / 'tool.mjs'
    collection_mjs = dsh_pkg_dir / 'collection.mjs'
    say(tool_mjs.is_file() and collection_mjs.is_file(), 'installed RT tool.mjs and collection.mjs resolved')
    dsh_real = str(Path(dsh).resolve())

    # (a) entry() failure diagnostics (nonzero, signal, epipe, badjson) + AbortSignal -> AbortError.
    stub = base / 'item3-entry-stub.mjs'
    stub.write_text(
        '''#!/usr/bin/env node
const mode = process.env.STUB_MODE;
if (mode === 'nonzero') {
  process.stderr.write('HEAD_TRUNCATED_728 ' + 'x'.repeat(6000) + '\\nTAIL_NONZERO_728\\n');
  process.exit(42);
} else if (mode === 'signal') {
  process.stderr.write('TAIL_SIGNAL_728\\n', () => { process.kill(process.pid, 'SIGKILL'); });
} else if (mode === 'epipe') {
  process.stderr.write('TAIL_EPIPE_728\\n');
  process.exit(7);
} else if (mode === 'badjson') {
  process.stderr.write('TAIL_JSON_728\\n');
  process.stdout.write('not-valid-json-728\\n');
  process.exit(0);
} else if (mode === 'sleep') {
  setTimeout(() => { process.stdout.write(JSON.stringify({ source: 'main' })); }, 10000);
}
''',
        encoding='utf-8',
    )
    stub.chmod(0o755)

    entry_script = r'''
import { pathToFileURL } from 'node:url';
const [, toolPath, cwd] = process.argv.slice(1);
const plugin = await import(pathToFileURL(toolPath).href);
const handlers = {}, logs = [];
const ctx = {
  shellEnv: { register() {} },
  effect() {},
  logger: { error: message => logs.push(message), info() {} },
  on: (name, handler) => { handlers[name] = handler; },
  sessionQuery: { observeSession: async () => ({ events: [], cursor: -1, [Symbol.dispose]() {} }) },
};
plugin.apply(ctx, { finishCheck: false });
const baseHeader = { version: 4, id: 'dsh-entry-728', createdAt: 1, isSeeded: false, cwd };
const runCase = async (mode, { signal, abortAfterMs, extraHeader } = {}) => {
  process.env.STUB_MODE = mode;
  logs.length = 0;
  const header = extraHeader ? { ...baseHeader, ...extraHeader } : baseHeader;
  const agent = { session: { id: header.id, header }, send() {}, ctx: {} };
  const controller = signal ? null : new AbortController();
  const activeSignal = signal ?? controller.signal;
  if (abortAfterMs !== undefined) setTimeout(() => controller.abort(), abortAfterMs);
  try {
    await handlers['agent/created']({ agent, source: 'startup', signal: activeSignal });
    return { ok: true, logs: [...logs] };
  } catch (error) {
    return { ok: false, name: error.name, message: error.message, logs: [...logs] };
  }
};
const preAborted = new AbortController();
preAborted.abort();
console.log(JSON.stringify({
  nonzero: await runCase('nonzero'),
  signal: await runCase('signal'),
  epipe: await runCase('epipe', { extraHeader: { pad: 'A'.repeat(256 * 1024) } }),
  badjson: await runCase('badjson'),
  preAborted: await runCase('sleep', { signal: preAborted.signal }),
  midAborted: await runCase('sleep', { abortAfterMs: 60 }),
}));
'''
    env_a = clean_host_env(
        GRAPHTRAJ_DSH_TOOL=str(stub),
        GRAPHTRAJ_DSH_PACKAGE=dsh_real,
        VERIFY728_NO_ECHO_SECRET=UNDECLARED_SECRET,
    )
    env_a['PATH'] = os.pathsep.join((str(Path(rt_python).parent), env_a.get('PATH', '')))
    code, out, err = run(
        [node, '--input-type=module', '-e', entry_script, dsh_real, str(tool_mjs), str(base)],
        base,
        timeout=60,
        env=env_a,
    )
    (evidence / 'item3-entry.json').write_text(out + err, encoding='utf-8')
    if not say(code == 0 and bool(out.strip()), f'entry() probe exited {code} ({one_line(err, 200)})'):
        return 1
    res_a = json.loads(out.strip().splitlines()[-1])

    nz = res_a['nonzero']
    say(
        not nz['ok'] and nz['message'].startswith('GraphTraj DSH Session entry failed')
        and all(t in nz['message'] for t in ('event=agent/created', 'code=42', 'signal=null', 'TAIL_NONZERO_728'))
        and 'HEAD_TRUNCATED_728' not in nz['message']
        and UNDECLARED_SECRET not in nz['message']
        and any('TAIL_NONZERO_728' in line for line in nz['logs']),
        'entry() non-zero exit reports event, exit code, bounded stderr tail without env echo',
    )
    sg = res_a['signal']
    say(
        not sg['ok'] and sg['message'].startswith('GraphTraj DSH Session entry failed')
        and all(t in sg['message'] for t in ('event=agent/created', 'code=null', 'signal=SIGKILL', 'TAIL_SIGNAL_728')),
        'entry() signal termination reports code=null, signal=SIGKILL, and stderr tail',
    )
    ep = res_a['epipe']
    say(
        not ep['ok'] and ep['message'].startswith('GraphTraj DSH Session entry failed')
        and all(t in ep['message'] for t in ('code=7', 'TAIL_EPIPE_728')),
        'entry() handles early stdin close (EPIPE) without masking exit code/stderr',
    )
    bj = res_a['badjson']
    say(
        not bj['ok'] and bj['message'].startswith('GraphTraj DSH Session entry failed')
        and all(t in bj['message'] for t in ('code=0', 'not-valid-json-728', 'TAIL_JSON_728')),
        'entry() reports invalid JSON stdout with stdout/stderr tail',
    )
    for key in ('preAborted', 'midAborted'):
        ab = res_a[key]
        say(
            not ab['ok'] and ab['name'] == 'AbortError'
            and 'GraphTraj DSH Session entry failed' not in ab['message']
            and ab['logs'] == [],
            f'entry() {key} rejects as AbortError without error logging',
        )

    # (b) Real DSH 0.3 session-checkpoint-policy (tools/execute -> sessions.flush) + incremental suffix + Worker barrier.
    flush_script = r'''
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';

const [dshReal, collectionPath] = process.argv.slice(1);
const req = createRequire(dshReal);
const load = name => import(pathToFileURL(req.resolve(name)).href);

const { Context } = await load('@deepseek-ai/cordis');
const dshSession = await load('@deepseek-ai/dsh-session');
const { buildSessionHeader } = dshSession;
const SessionStore = dshSession.SessionStore ?? (await load('@deepseek-ai/dsh-session-store')).SessionStore;
const { SessionQueryEngine } = await load('@deepseek-ai/dsh-session-query');
const checkpointPolicy = await load('@deepseek-ai/dsh-session-checkpoint-policy');
const { installCollection } = await import(pathToFileURL(collectionPath).href);

const ctx = new Context();
let ArraySessionData = null;
if (!dshSession.SessionStore) {
  const { SessionDataService, ArraySessionData: Data } = await load('@deepseek-ai/dsh-session-data');
  const { SessionProjectionRegistry } = await load('@deepseek-ai/dsh-session-projection');
  ArraySessionData = Data;
  await ctx.plugin(SessionDataService).await();
  await ctx.plugin(SessionStore).await();
  await ctx.plugin(SessionProjectionRegistry).await();
} else {
  await ctx.plugin(SessionStore).await();
}
await ctx.plugin(SessionQueryEngine).await();

function createSession(id, options) {
  if (typeof ctx.sessions.create === 'function') return ctx.sessions.create(id, options);
  const header = buildSessionHeader(id, options.meta);
  const data = new ArraySessionData({
    header,
    events: options.seed ?? [],
    inheritedEventCount: options.inheritedEventCount ?? 0,
  }, ctx.sessionData);
  const session = ctx.sessions.prepare(data, { mode: 'create' });
  ctx.sessions.enter(session);
  ctx.sessions.announce(session);
  return session;
}

const attachmentReads = [];
ctx.attachments = {
  readImage: async ref => { attachmentReads.push(ref.attachmentId); return { data: Buffer.from('img') }; },
  async *readFileStream(ref) { attachmentReads.push(ref.attachmentId); yield Buffer.from('abc'); },
};
const errors = [];
const originalError = ctx.logger.error.bind(ctx.logger);
ctx.logger.error = (...args) => {
  errors.push(args.map(String).join(' '));
  return originalError(...args);
};

// Wire REAL DSH 0.3 session-checkpoint-policy (tools/execute -> ctx.sessions.flush).
checkpointPolicy.apply(ctx);

const sentBatches = [];
let mode = 'ok';
let failCount = 0;
async function entry(agent, payload) {
  if (mode === 'fail') {
    failCount += 1;
    throw new Error('GraphTraj DSH Session entry failed (event=session/collect, code=1, signal=null, stderr=simulated-collect-crash-728)');
  }
  if (mode === 'deferred') return { deferred: true };
  const seqs = payload.records.map(r => r.event.seq);
  sentBatches.push({ session: agent.session.id, seqs });
  return { session: `dsh:${agent.session.id}`, position: seqs.at(-1) ?? -1, saved: true };
}

const collect = installCollection(ctx, entry);

// 1. Main: initial prefix with attachment, then incremental suffix flushes + idle flush.
delete process.env.GRAPHTRAJ_ROLE;
const session = createSession('main-checkpoint-728', { meta: { cwd: process.cwd() } });
const agent = { session };
session.append('extension/attachment', { file: { attachmentId: 'att-728', bytes: 3 } });
await collect(agent, 'startup');
await ctx.sessions.flush(session);

session.append('turn/start', { turn: 0 });
await ctx.sessions.flush(session);
session.append('step/start', { turn: 0, step: 0 });
await ctx.sessions.flush(session);

const batchesBeforeIdle = sentBatches.length;
await ctx.sessions.flush(session);
const batchesAfterIdle = sentBatches.length;

// 2. Persistent session/collect failure under REAL session-checkpoint-policy must NOT block mcp__graphtraj__tasks.
mode = 'fail';
failCount = 0;
errors.length = 0;
session.append('tool/call', { turn: 0, step: 0, callId: 'c728', name: 'mcp__graphtraj__tasks', arguments: '{}' });

let toolRan = false;
const toolResult = await ctx.waterfall(
  'tools/execute',
  { agent, parent: undefined, signal: new AbortController().signal },
  async () => { toolRan = true; return { ok: true, tool: 'mcp__graphtraj__tasks' }; },
);

// 3. Recovery drains pending seq 3 incrementally.
mode = 'ok';
await ctx.sessions.flush(session);

// 4. Controlled worker keeps strict fail-closed flush barrier.
process.env.GRAPHTRAJ_ROLE = 'engineer';
const workerSession = createSession('worker-barrier-728', { meta: { cwd: process.cwd() } });
const workerAgent = { session: workerSession };
mode = 'deferred';
await collect(workerAgent, 'startup');
let workerDeferredError = null;
try { await ctx.sessions.flush(workerSession); } catch (error) { workerDeferredError = error.message; }

mode = 'fail';
let workerFailError = null;
try { await ctx.sessions.flush(workerSession); } catch (error) { workerFailError = error.message; }

mode = 'ok';
delete process.env.GRAPHTRAJ_ROLE;
await ctx.fiber.dispose();

console.log(JSON.stringify({
  hasRealCheckpointPolicy: typeof checkpointPolicy.apply === 'function',
  sentBatches,
  attachmentReads,
  batchesBeforeIdle,
  batchesAfterIdle,
  failCount,
  toolRan,
  toolResult,
  errors,
  workerDeferredError,
  workerFailError,
}));
'''
    env_b = clean_host_env(GRAPHTRAJ_DSH_PACKAGE=dsh_real)
    code, out, err = run(
        [node, '--input-type=module', '-e', flush_script, dsh_real, str(collection_mjs)],
        base,
        timeout=60,
        env=env_b,
    )
    (evidence / 'item3-flush.json').write_text(out + err, encoding='utf-8')
    if not say(code == 0 and bool(out.strip()), f'DSH 0.3 checkpoint-policy probe exited {code} ({one_line(err, 200)})'):
        return 1
    res_b = json.loads(out.strip().splitlines()[-1])

    say(res_b['hasRealCheckpointPolicy'] is True, 'loaded real @deepseek-ai/dsh-session-checkpoint-policy from DSH 0.3')
    main_batches = [b['seqs'] for b in res_b['sentBatches'] if b['session'] == 'main-checkpoint-728']
    say(
        main_batches == [[0], [1], [2], [3]] and res_b['attachmentReads'] == ['att-728']
        and res_b['batchesBeforeIdle'] == res_b['batchesAfterIdle'],
        f'incremental suffix drain & idle no-op verified (batches={main_batches}; attachmentReads={res_b["attachmentReads"]})',
    )
    say(
        res_b['failCount'] >= 2 and res_b['toolRan'] is True
        and res_b['toolResult'] == {'ok': True, 'tool': 'mcp__graphtraj__tasks'},
        f'simulated session/collect failure under session-checkpoint-policy did NOT block mcp__graphtraj__tasks '
        f'(failCount={res_b["failCount"]}; toolRan={res_b["toolRan"]})',
    )
    say(
        any(
            'Session flush collection deferred' in line
            and 'session=main-checkpoint-728' in line
            and 'acknowledged=2' in line
            and 'code=1' in line
            and 'simulated-collect-crash-728' in line
            for line in res_b['errors']
        ),
        'ctx.logger.error recorded complete session/collect diagnostic on deferred flush',
    )
    say(
        res_b['workerDeferredError'] == 'GraphTraj Session collection awaits its Runner binding'
        and 'simulated-collect-crash-728' in (res_b['workerFailError'] or ''),
        'controlled Worker (GRAPHTRAJ_ROLE) preserves strict fail-closed flush barrier',
    )
    return FAILED[0]


# --------------------------------------------------------------------------------------------------------------- item 4
class AntigravityProbeClient:
    """Drive real installed antigravity.host serve and graftling.antigravity.hook subprocesses."""

    def __init__(self, project: Path, home: Path) -> None:
        self.project = project
        self.home = home
        self.plugin = project / '.agents' / 'plugins' / 'graphtraj'
        self.hooks = json.loads((self.plugin / 'hooks.json').read_text(encoding='utf-8'))['graphtraj']
        server = json.loads((self.plugin / 'mcp_config.json').read_text(encoding='utf-8'))['mcpServers']['graphtraj']
        self.messages: list[dict] = []
        self.elicitations: list[dict] = []
        self.lock = threading.Lock()
        self.next_id = 0
        self.env = clean_host_env(HOME=str(home))
        self.process = subprocess.Popen(
            [server['command'], *server['args']],
            cwd=server['cwd'],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            env=self.env,
        )
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        self.initialized = self.reply(self.send('initialize', {'capabilities': {'elicitation': {}}}))

    def _read(self) -> None:
        assert self.process.stdout is not None
        for line in self.process.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if message.get('method') == 'elicitation/create':
                with self.lock:
                    self.elicitations.append(message)
                # Mirror Remote Control auto-cancel so any unexpected elicitation immediately surfaces.
                self._write({'jsonrpc': '2.0', 'id': message['id'], 'result': {'action': 'cancel'}})
            with self.lock:
                self.messages.append(message)

    def _write(self, message: dict) -> None:
        assert self.process.stdin is not None
        with self.lock:
            self.process.stdin.write(json.dumps(message) + '\n')
            self.process.stdin.flush()

    def send(self, method: str, params: dict) -> int:
        with self.lock:
            self.next_id += 1
            identity = self.next_id
        self._write({'jsonrpc': '2.0', 'id': identity, 'method': method, 'params': params})
        return identity

    def reply(self, identity: int, seconds: float = 60.0) -> dict:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            with self.lock:
                found = [item for item in self.messages if item.get('id') == identity and 'method' not in item]
            if found:
                return found[0]
            time.sleep(0.01)
        raise TimeoutError(f'No MCP reply for request {identity}; host.log:\n{self.log()}')

    def hook(self, event_name: str, document: dict) -> dict:
        handlers = self.hooks[event_name]
        command = handlers[0]['hooks'][0]['command'] if 'matcher' in handlers[0] else handlers[0]['command']
        finished = subprocess.run(
            command,
            shell=True,
            cwd=self.plugin,
            input=json.dumps(document),
            capture_output=True,
            text=True,
            timeout=60,
            env=self.env,
        )
        if finished.returncode != 0:
            raise RuntimeError(f'{event_name} hook exited {finished.returncode}: {finished.stderr}')
        return json.loads(finished.stdout)

    def tool_event(self, conversation: str, tool: str, arguments: dict) -> dict:
        return {
            'conversationId': conversation,
            'workspacePaths': [str(self.project)],
            'toolCall': {'name': f'mcp_graphtraj_graphtraj_{tool}', 'args': arguments},
            'stepIdx': 1,
            'lastUserInput': 'verify-728',
        }

    def tools_call(self, tool: str, arguments: dict) -> dict:
        return self.reply(self.send('tools/call', {'name': tool, 'arguments': arguments}))['result']

    def log(self) -> str:
        log_file = self.project / '.graphtraj' / 'antigravity-host' / 'host.log'
        return log_file.read_text(encoding='utf-8', errors='replace') if log_file.is_file() else '(no host.log)'

    def close(self) -> int:
        try:
            if self.process.stdin and not self.process.stdin.closed:
                self.process.stdin.close()
            return self.process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            try:
                return self.process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.process.kill()
                return self.process.wait(timeout=10)


def _mcp_doc(result: dict) -> dict:
    """Decode the JSON text block of an MCP tools/call result."""
    if isinstance(result.get('structuredContent'), dict):
        return result['structuredContent']
    text = '\n'.join(block.get('text', '') for block in result.get('content') or [] if block.get('type') == 'text')
    try:
        return json.loads(text)
    except ValueError:
        return {'raw': text}


def item4(ag_dir: str, evidence_dir: str, rt_python: str) -> int:
    """Antigravity Remote Control PreToolUse force_ask approval end-to-end check."""
    from graphtraj.configuration.project_configuration import default_configuration_content

    base = Path(ag_dir).resolve()
    evidence = Path(evidence_dir)
    evidence.mkdir(parents=True, exist_ok=True)
    project = base / 'project'
    home = base / 'home'
    for directory in (project, home):
        if directory.exists():
            shutil.rmtree(directory)
        directory.mkdir(parents=True)

    data = project / '.graphtraj'
    data.mkdir(parents=True)
    config = yaml.safe_load(default_configuration_content(project, project)) or {}
    (data / 'config.yml').write_text(yaml.safe_dump(config, sort_keys=False), encoding='utf-8')
    roles_path = data / 'roles.yml'
    roles_path.write_text(
        yaml.safe_dump({
            'roles': {'engineer': {'runtime': 'codex', 'model': 'm-base-728'}},
            'role_tree': {'engineer': {}},
        }, sort_keys=False),
        encoding='utf-8',
    )

    # 1. Generate workspace plugin configuration via installed RT (--write --no-sidecar).
    code, out, err = run(
        [rt_python, '-P', '-m', 'graphtraj.runtimes.antigravity.host', 'configuration',
         '--project', str(project), '--write', '--no-sidecar'],
        project,
        env=clean_host_env(HOME=str(home)),
    )
    say(code == 0, f'antigravity.host configuration --write --no-sidecar exited {code} ({one_line(err, 160)})')
    if code != 0:
        return 1

    hooks_doc = json.loads((project / '.agents' / 'plugins' / 'graphtraj' / 'hooks.json').read_text(encoding='utf-8'))
    timeouts = [h.get('timeout') for g in hooks_doc['graphtraj']['PreToolUse'] for h in g['hooks']]
    say(timeouts and all(t == 60 for t in timeouts), f'generated hooks.json sets PreToolUse timeout=60 ({timeouts})')

    client = AntigravityProbeClient(project, home)
    try:
        conversation = str(uuid4())
        start_reply = client.hook(
            'SessionStart',
            {'conversationId': conversation, 'workspacePaths': [str(project)], 'lastUserInput': 'verify-728'},
        )
        say(isinstance(start_reply, dict), f'SessionStart hook succeeded ({one_line(start_reply, 120)})')

        # 2. Non-reviewed read-only role_organization -> PreToolUse emits {"decision": "allow"}.
        read_args = {'action': 'execute', 'feature': 'role_organization', 'arguments': {}}
        read_ev = client.tool_event(conversation, 'tasks', read_args)
        read_dec = client.hook('PreToolUse', read_ev)
        say(read_dec == {'decision': 'allow'}, f'non-reviewed call emits allow ({read_dec})')
        read_res = client.tools_call('tasks', read_args)
        client.hook('PostToolUse', read_ev)
        say(not read_res.get('isError'), 'non-reviewed tools/call executed cleanly')

        # 3. Reviewed inline role_organization -> force_ask, single-use allow persists without elicitation/create.
        inline_args = {
            'action': 'execute',
            'feature': 'role_organization',
            'arguments': {'change': {'set_presets': {'reviewer_inline': {'runtime': 'codex', 'model': 'm-inline'}}}},
        }
        before_bytes = roles_path.read_bytes()
        inline_ev = client.tool_event(conversation, 'tasks', inline_args)
        inline_dec = client.hook('PreToolUse', inline_ev)
        say(
            inline_dec.get('decision') == 'force_ask' and isinstance(inline_dec.get('reason'), str)
            and 'reviewer_inline' in inline_dec['reason'] and roles_path.read_bytes() == before_bytes,
            f'reviewed inline call emits force_ask with reason and zero pre-call side effects '
            f'(decision={inline_dec.get("decision")})',
        )
        inline_res = client.tools_call('tasks', inline_args)
        client.hook('PostToolUse', inline_ev)
        inline_doc = _mcp_doc(inline_res)
        say(
            not inline_res.get('isError') and inline_doc.get('applied') is True
            and 'reviewer_inline' in yaml.safe_load(roles_path.read_text(encoding='utf-8'))['roles'],
            f'approved inline tools/call persisted once (isError={inline_res.get("isError")}; applied={inline_doc.get("applied")})',
        )

        # 4. Reviewed arguments_file call -> force_ask, approved persists once, replay rejected.
        args_file = project / 'role-change-728.json'
        args_file.write_text(
            json.dumps({'change': {'set_presets': {'reviewer_file': {'runtime': 'codex', 'model': 'm-file'}}}}),
            encoding='utf-8',
        )
        file_args = {'action': 'execute', 'feature': 'role_organization', 'arguments_file': args_file.name}
        before_bytes = roles_path.read_bytes()
        file_ev = client.tool_event(conversation, 'tasks', file_args)
        file_dec = client.hook('PreToolUse', file_ev)
        say(
            file_dec.get('decision') == 'force_ask' and isinstance(file_dec.get('reason'), str)
            and 'reviewer_file' in file_dec['reason'] and roles_path.read_bytes() == before_bytes,
            f'reviewed arguments_file call emits force_ask with reason and zero pre-call side effects '
            f'(decision={file_dec.get("decision")})',
        )
        file_res = client.tools_call('tasks', file_args)
        client.hook('PostToolUse', file_ev)
        file_doc = _mcp_doc(file_res)
        say(
            not file_res.get('isError') and file_doc.get('applied') is True
            and 'reviewer_file' in yaml.safe_load(roles_path.read_text(encoding='utf-8'))['roles'],
            f'approved arguments_file tools/call persisted once (applied={file_doc.get("applied")})',
        )
        # Replay without a fresh PreToolUse must fail closed.
        replay_res = client.tools_call('tasks', file_args)
        say(bool(replay_res.get('isError')), f'replaying consumed approval fails closed ({one_line(_mcp_doc(replay_res), 160)})')

        # 5. Denied / unconsumed + PostToolUse leaves no replay token.
        deny_post_args = {
            'action': 'execute',
            'feature': 'role_organization',
            'arguments': {'change': {'set_presets': {'reviewer_denied_post': {'runtime': 'codex', 'model': 'm-deny'}}}},
        }
        before_bytes = roles_path.read_bytes()
        dp_ev = client.tool_event(conversation, 'tasks', deny_post_args)
        dp_dec = client.hook('PreToolUse', dp_ev)
        client.hook('PostToolUse', dp_ev)
        dp_replay = client.tools_call('tasks', deny_post_args)
        say(
            dp_dec.get('decision') == 'force_ask' and bool(dp_replay.get('isError'))
            and roles_path.read_bytes() == before_bytes,
            f'unconsumed PreToolUse discarded on PostToolUse (no replay; error={one_line(_mcp_doc(dp_replay), 140)})',
        )

        # 6. Denied / unconsumed + Stop leaves no replay token.
        deny_stop_args = {
            'action': 'execute',
            'feature': 'role_organization',
            'arguments': {'change': {'set_presets': {'reviewer_denied_stop': {'runtime': 'codex', 'model': 'm-stop'}}}},
        }
        before_bytes = roles_path.read_bytes()
        ds_ev = client.tool_event(conversation, 'tasks', deny_stop_args)
        ds_dec = client.hook('PreToolUse', ds_ev)
        client.hook('Stop', {'conversationId': conversation, 'workspacePaths': [str(project)], 'terminationReason': 'USER_CANCELED'})
        ds_replay = client.tools_call('tasks', deny_stop_args)
        say(
            ds_dec.get('decision') == 'force_ask' and bool(ds_replay.get('isError'))
            and roles_path.read_bytes() == before_bytes,
            f'unconsumed PreToolUse discarded on Stop (no replay; error={one_line(_mcp_doc(ds_replay), 140)})',
        )

        # 7. Tampering with arguments_file between PreToolUse and tools/call fails closed.
        tamper_file = project / 'tamper-728.json'
        tamper_file.write_text(
            json.dumps({'change': {'set_presets': {'reviewer_ok': {'runtime': 'codex', 'model': 'm-ok'}}}}),
            encoding='utf-8',
        )
        tamper_args = {'action': 'execute', 'feature': 'role_organization', 'arguments_file': tamper_file.name}
        before_bytes = roles_path.read_bytes()
        t_ev = client.tool_event(conversation, 'tasks', tamper_args)
        t_dec = client.hook('PreToolUse', t_ev)
        tamper_file.write_text(
            json.dumps({'change': {'set_presets': {'reviewer_evil': {'runtime': 'codex', 'model': 'm-evil'}}}}),
            encoding='utf-8',
        )
        t_res = client.tools_call('tasks', tamper_args)
        client.hook('PostToolUse', t_ev)
        t_doc = _mcp_doc(t_res)
        say(
            t_dec.get('decision') == 'force_ask' and bool(t_res.get('isError'))
            and 'native-approval-stale' in json.dumps(t_doc)
            and roles_path.read_bytes() == before_bytes,
            f'tampered arguments_file fails closed with native-approval-stale ({one_line(t_doc, 160)})',
        )

        # 8. Underlying state drift between PreToolUse and tools/call fails closed.
        drift_args = {
            'action': 'execute',
            'feature': 'role_organization',
            'arguments': {'change': {'set_presets': {'reviewer_drift': {'runtime': 'codex', 'model': 'm-drift'}}}},
        }
        d_ev = client.tool_event(conversation, 'tasks', drift_args)
        d_dec = client.hook('PreToolUse', d_ev)
        # Mutate roles.yml externally while waiting for approval.
        drifted = yaml.safe_load(roles_path.read_text(encoding='utf-8'))
        drifted['roles']['external_drift'] = {'runtime': 'codex', 'model': 'm-ext'}
        roles_path.write_text(yaml.safe_dump(drifted, sort_keys=False), encoding='utf-8')
        d_res = client.tools_call('tasks', drift_args)
        client.hook('PostToolUse', d_ev)
        d_doc = _mcp_doc(d_res)
        final_roles = yaml.safe_load(roles_path.read_text(encoding='utf-8'))['roles']
        say(
            d_dec.get('decision') == 'force_ask' and bool(d_res.get('isError'))
            and 'native-approval-stale' in json.dumps(d_doc)
            and 'reviewer_drift' not in final_roles,
            f'underlying state drift fails closed with native-approval-stale ({one_line(d_doc, 160)})',
        )

        # 9. Zero MCP elicitation/create requests sent during the entire session.
        say(
            client.elicitations == [],
            f'zero MCP elicitation/create requests sent during entire session (count={len(client.elicitations)})',
        )
        (evidence / 'item4-summary.json').write_text(
            json.dumps({
                'pretooluse_timeouts': timeouts,
                'elicitation_count': len(client.elicitations),
                'final_roles': sorted(final_roles),
            }, indent=1),
            encoding='utf-8',
        )
    finally:
        exit_code = client.close()
        (evidence / 'item4-host.log').write_text(client.log(), encoding='utf-8')
        fact(f'antigravity.host serve exited {exit_code}')
    return FAILED[0]


# --------------------------------------------------------------------------------------------------------------- item 5

_ACP_PROBE_SCRIPT = '''#!{rt_python}
import json
import sys
from pathlib import Path

scenario_path = Path(sys.argv[3])
report_path   = Path(sys.argv[4])
scenarios     = json.loads(scenario_path.read_text(encoding='utf-8'))
report        = {{'mcpServers': None, 'mode': None, 'responses': []}}


def send(doc):
    sys.stdout.write(json.dumps(doc) + '\\n')
    sys.stdout.flush()


def recv():
    line = sys.stdin.readline()
    if not line:
        return None
    return json.loads(line)


while True:
    msg = recv()
    if msg is None:
        break
    method = msg.get('method')
    ident  = msg.get('id')
    params = msg.get('params') or {{}}
    if method == 'initialize':
        send({{'jsonrpc': '2.0', 'id': ident, 'result': {{
            'protocolVersion': 1,
            'agentCapabilities': {{'loadSession': False}},
        }}}})
    elif method == 'session/new':
        report['mcpServers'] = params.get('mcpServers')
        send({{'jsonrpc': '2.0', 'id': ident, 'result': {{
            'sessionId': 'acp-728-session',
            'models': {{
                'availableModels': [{{'modelId': 'probe-model', 'name': 'Probe'}}],
                'currentModelId': 'probe-model',
            }},
        }}}})
    elif method == 'session/set_mode':
        report['mode'] = params.get('modeId')
        send({{'jsonrpc': '2.0', 'id': ident, 'result': {{}}}})
    elif method == 'session/prompt':
        for case in scenarios:
            req_id = case['id']
            send({{
                'jsonrpc': '2.0',
                'id': req_id,
                'method': 'session/request_permission',
                'params': {{
                    'sessionId': 'acp-728-session',
                    'toolCall': case['toolCall'],
                    'options': case['options'],
                }},
            }})
            while True:
                reply = recv()
                if reply is None:
                    break
                if reply.get('id') == req_id and ('result' in reply or 'error' in reply):
                    report['responses'].append({{'id': req_id, 'reply': reply}})
                    break
        report_path.write_text(json.dumps(report, indent=1), encoding='utf-8')
        send({{'jsonrpc': '2.0', 'id': ident, 'result': {{'stopReason': 'end_turn'}}}})
    elif ident is not None:
        send({{'jsonrpc': '2.0', 'id': ident, 'result': {{}}}})
'''


def _run_acp_boundary_session(
    project: Path,
    work_dir: Path,
    probe_script: Path,
    *,
    label: str,
    mode: str | None,
    scenarios: list[dict],
) -> tuple[dict, list[dict], dict]:
    """Run installed AntigravityManagedExecution against the real ACP JSON-RPC probe subprocess."""
    from graphtraj.runtimes.antigravity.managed_session import AntigravityManagedExecution

    session_dir = work_dir / f'exec-{label}'
    wt_dir      = work_dir / f'wt-{label}'
    session_dir.mkdir(parents=True, exist_ok=True)
    wt_dir.mkdir(parents=True, exist_ok=True)
    scenario_file = work_dir / f'scenarios-{label}.json'
    report_file   = work_dir / f'report-{label}.json'
    scenario_file.write_text(json.dumps(scenarios, indent=1), encoding='utf-8')

    request: dict[str, object] = {
        'executable':    str(probe_script),
        'arguments':     [str(scenario_file), str(report_file)],
        'worktree_path': str(wt_dir),
        'harness_root':  str(project),
    }
    if mode is not None:
        request['mode'] = mode

    created_info: dict[str, object] = {}
    notices: list[dict] = []

    def on_created(session_id: str, pid: int) -> None:
        created_info['session_id'] = session_id
        created_info['pid'] = pid

    execution = AntigravityManagedExecution(request, f'probe {label}', session_dir, on_created, None)
    say(
        execution.mcp_server == 'graphtraj' and execution.own_mcp_tools() == frozenset({'subagents', 'tasks'}),
        f'{label}: AntigravityManagedExecution exposes mcp_server={execution.mcp_server!r}, '
        f'own_mcp_tools={sorted(execution.own_mcp_tools())}',
    )

    def handle_notice(details: dict) -> None:
        pending_ids = [item.get('request_id') for item in execution.requests()]
        notices.append({
            'request_id':  details.get('request_id'),
            'in_pending':  details.get('request_id') in pending_ids,
            'tool_call':   (details.get('params') or {}).get('toolCall'),
        })

        def decline_async(token: str) -> None:
            try:
                execution.reply(token, {'decision': 'decline'})
            except Exception:
                pass

        threading.Thread(target=decline_async, args=(details['request_token'],), daemon=True).start()

    execution.parent_notice = handle_notice
    outcome = execution.run()
    report = json.loads(report_file.read_text(encoding='utf-8')) if report_file.is_file() else {}
    return outcome, notices, report


def item5(
    ag_dir: str,
    evidence_dir: str,
    rt_python: str,
    gt: str,
    agy_model: str = '',
    skip_live_agy: str = '0',
) -> int:
    """Verify Antigravity subagent mode='auto' own controlled MCP local auto-allow (live agy acp + ACP protocol)."""
    from graftling import AgentsResult
    from graphtraj.runtimes.antigravity.managed_session import AntigravityChildExecution

    base     = Path(ag_dir) / 'item5'
    evidence = Path(evidence_dir)
    if base.exists():
        shutil.rmtree(base)
    base.mkdir(parents=True, exist_ok=True)
    evidence.mkdir(parents=True, exist_ok=True)

    # -- Part (b): Deterministic ACP JSON-RPC boundary check on installed AntigravityManagedExecution.
    proj = base / 'acp-project'
    roles_doc = {'roles': {'engineer': {'runtime': 'antigravity', 'model': 'm-probe'}}, 'role_tree': {'engineer': {}}}
    say(init_project_repo(proj, gt, roles_doc, register_task=False), 'initialized isolated project for item5 ACP checks')

    probe_script = base / 'acp_probe.py'
    probe_script.write_text(_ACP_PROBE_SCRIPT.format(rt_python=rt_python), encoding='utf-8')
    probe_script.chmod(0o755)

    allow_once_only = [
        {'optionId': 'opt-once', 'name': 'Allow once', 'kind': 'allow_once'},
        {'optionId': 'opt-deny', 'name': 'Deny', 'kind': 'reject_once'},
    ]
    allow_both = [
        {'optionId': 'opt-once', 'name': 'Allow once', 'kind': 'allow_once'},
        {'optionId': 'opt-always', 'name': 'Always allow', 'kind': 'allow_always'},
        {'optionId': 'opt-deny', 'name': 'Deny', 'kind': 'reject_once'},
    ]

    auto_scenarios = [
        {
            'id': 'own-call-subagents',
            'toolCall': {
                'name': 'call_mcp_tool',
                'rawInput': {'ServerName': 'graphtraj', 'ToolName': 'subagents', 'Arguments': {'action': 'discover'}},
            },
            'options': allow_once_only,
        },
        {
            'id': 'own-call-tasks-both',
            'toolCall': {
                'name': 'call_mcp_tool',
                'rawInput': {'ServerName': 'graphtraj', 'ToolName': 'tasks', 'Arguments': {'action': 'discover'}},
            },
            'options': allow_both,
        },
        {
            'id': 'own-direct-subagents',
            'toolCall': {'name': 'mcp_graphtraj_subagents', 'rawInput': {'action': 'discover'}},
            'options': allow_once_only,
        },
        {
            'id': 'own-direct-tasks',
            'toolCall': {'name': 'mcp_graphtraj_tasks', 'rawInput': {'action': 'discover'}},
            'options': allow_once_only,
        },
        {
            'id': 'external-mcp',
            'toolCall': {
                'name': 'call_mcp_tool',
                'rawInput': {'ServerName': 'external_unknown', 'ToolName': 'tasks', 'Arguments': {}},
            },
            'options': allow_both,
        },
        {
            'id': 'unknown-own-tool',
            'toolCall': {
                'name': 'call_mcp_tool',
                'rawInput': {'ServerName': 'graphtraj', 'ToolName': 'unknown_tool', 'Arguments': {}},
            },
            'options': allow_both,
        },
        {
            'id': 'bypass-sandbox',
            'toolCall': {
                'name': 'call_mcp_tool',
                'rawInput': {'ServerName': 'graphtraj', 'ToolName': 'tasks', 'BypassSandbox': True},
            },
            'options': allow_both,
        },
    ]

    auto_outcome, auto_notices, auto_report = _run_acp_boundary_session(
        proj, base, probe_script, label='auto', mode='auto', scenarios=auto_scenarios,
    )
    servers = auto_report.get('mcpServers') or []
    say(
        auto_outcome.get('outcome') == 'completed'
        and len(servers) == 1
        and servers[0].get('name') == 'graphtraj'
        and servers[0].get('args') == ['-I', '-m', 'graphtraj.interfaces.mcp'],
        f'ACP auto session bound own graphtraj MCP server ({one_line(servers, 140)})',
    )

    by_id = {
        entry['id']: ((entry.get('reply') or {}).get('result') or {}).get('outcome')
        for entry in auto_report.get('responses') or []
    }
    notice_ids = [item['request_id'] for item in auto_notices]
    say(
        by_id.get('own-call-subagents') == {'outcome': 'selected', 'optionId': 'opt-once'}
        and by_id.get('own-call-tasks-both') == {'outcome': 'selected', 'optionId': 'opt-always'}
        and by_id.get('own-direct-subagents') == {'outcome': 'selected', 'optionId': 'opt-once'}
        and by_id.get('own-direct-tasks') == {'outcome': 'selected', 'optionId': 'opt-once'}
        and not any(rid.startswith('own-') for rid in notice_ids),
        f'mode="auto" locally auto-allowed all 4 own graphtraj subagents/tasks forms with zero parent_notice '
        f'(answers={ {k: by_id.get(k) for k in ("own-call-subagents", "own-call-tasks-both", "own-direct-subagents", "own-direct-tasks")} })',
    )
    escalated_expected = ['external-mcp', 'unknown-own-tool', 'bypass-sandbox']
    say(
        notice_ids == escalated_expected
        and all(item['in_pending'] for item in auto_notices)
        and all(by_id.get(rid) == {'outcome': 'selected', 'optionId': 'opt-deny'} for rid in escalated_expected),
        f'external MCP, unknown graphtraj tool, and BypassSandbox=True all stayed pending and triggered parent_notice '
        f'(escalated={notice_ids})',
    )

    non_auto_scenarios = [
        {
            'id': 'own-call-tasks-plan',
            'toolCall': {
                'name': 'call_mcp_tool',
                'rawInput': {'ServerName': 'graphtraj', 'ToolName': 'tasks', 'Arguments': {'action': 'discover'}},
            },
            'options': allow_both,
        },
    ]
    plan_outcome, plan_notices, plan_report = _run_acp_boundary_session(
        proj, base, probe_script, label='non-auto', mode='plan', scenarios=non_auto_scenarios,
    )
    plan_by_id = {
        entry['id']: ((entry.get('reply') or {}).get('result') or {}).get('outcome')
        for entry in plan_report.get('responses') or []
    }
    say(
        plan_outcome.get('outcome') == 'completed'
        and [item['request_id'] for item in plan_notices] == ['own-call-tasks-plan']
        and all(item['in_pending'] for item in plan_notices)
        and plan_by_id.get('own-call-tasks-plan') == {'outcome': 'selected', 'optionId': 'opt-deny'},
        f'non-auto mode ("plan") still holds own graphtraj MCP call and triggers parent_notice '
        f'(answer={plan_by_id.get("own-call-tasks-plan")})',
    )

    # -- Part (a): Real agy acp session via installed AntigravityChildExecution (subclass of AntigravityManagedExecution).
    live_summary: dict[str, object] = {'skipped': skip_live_agy == '1'}
    if skip_live_agy == '1':
        fact('item5 live agy acp sub-check skipped via VERIFY728_SKIP_LIVE_AGY=1 (Engineer rehearsal only; Main must run live)')
    else:
        agy_bin = shutil.which('agy')
        if not say(bool(agy_bin), f'real agy binary resolved on PATH ({agy_bin or "missing"})'):
            return FAILED[0]

        live_wt  = base / 'live-wt'
        live_dir = base / 'live-exec'
        live_wt.mkdir(parents=True, exist_ok=True)
        live_dir.mkdir(parents=True, exist_ok=True)

        perm_events: list[dict] = []
        perm_answers: list[dict] = []
        live_notices: list[dict] = []
        mcp_calls: list[dict] = []

        class _ObservedLiveChild(AntigravityChildExecution):
            """Thin observation-only wrapper around installed AntigravityChildExecution (no logic changed)."""

            def _permission(self, message: dict) -> None:
                params = message.get('params') or {}
                perm_events.append({
                    'id':       message.get('id'),
                    'toolCall': params.get('toolCall'),
                    'options':  params.get('options'),
                    'is_own':   self._is_own_mcp_call(params),
                })
                super()._permission(message)

            def _answer(self, identity: object, result: dict) -> None:
                perm_answers.append({'id': identity, 'result': result})
                super()._answer(identity, result)

        live_request: dict[str, object] = {
            'executable':    agy_bin,
            'worktree_path': str(live_wt),
            'mode':          'auto',
        }
        if agy_model.strip():
            live_request['model'] = agy_model.strip()

        live_prompt = (
            'Call the tasks tool on your graphtraj MCP server once with {"action": "discover"}. '
            'Do not run any shell commands or edit any files. '
            'After the tool call returns, reply with DONE.'
        )

        def on_subagents(arguments: dict) -> AgentsResult:
            mcp_calls.append({'tool': 'subagents', 'arguments': arguments})
            return AgentsResult({'ok': True, 'tool': 'subagents', 'received': arguments})

        tasks_descriptor = {
            'name':        'tasks',
            'description': 'Discover or query project tasks.',
            'inputSchema': {
                'type':       'object',
                'properties': {'action': {'type': 'string'}},
                'required':   ['action'],
            },
        }

        def on_tasks(arguments: dict) -> AgentsResult:
            mcp_calls.append({'tool': 'tasks', 'arguments': arguments})
            return AgentsResult({'ok': True, 'tool': 'tasks', 'features': ['task_graph', 'task_integrate']})

        live_exec = _ObservedLiveChild(
            live_request, live_prompt, live_dir, lambda session_id, pid: None, None,
        )
        live_exec.agent_call    = on_subagents
        live_exec.extra_tools   = {'tasks': (tasks_descriptor, on_tasks)}
        live_exec.parent_notice = live_notices.append

        # Safety guard so a stalled external session never hangs indefinitely.
        live_done = threading.Event()

        def watchdog() -> None:
            if not live_done.wait(240):
                live_exec.terminate()

        threading.Thread(target=watchdog, daemon=True).start()
        try:
            live_result = live_exec.run()
        except Exception as error:
            live_done.set()
            say(False, f'real agy acp session failed: {type(error).__name__}: {one_line(error, 200)}')
            stderr_log = live_dir / 'stderr.log'
            if stderr_log.is_file():
                (evidence / 'item5-live-stderr.log').write_text(stderr_log.read_text(encoding='utf-8', errors='replace'), encoding='utf-8')
            return FAILED[0]
        live_done.set()

        stderr_log = live_dir / 'stderr.log'
        if stderr_log.is_file():
            (evidence / 'item5-live-stderr.log').write_text(stderr_log.read_text(encoding='utf-8', errors='replace'), encoding='utf-8')

        own_perms = [ev for ev in perm_events if ev.get('is_own')]
        answers_by_id = {ans['id']: ans['result'] for ans in perm_answers}
        own_all_selected = all(
            ((answers_by_id.get(ev['id']) or {}).get('outcome') or {}).get('outcome') == 'selected'
            for ev in own_perms
        )
        fact(
            f'real agy acp: model={live_exec.model!r}; mcp_calls={len(mcp_calls)}; '
            f'permission_requests={len(perm_events)} (own={len(own_perms)}); parent_notices={len(live_notices)}'
        )
        say(
            live_result.get('outcome') == 'completed' and bool(live_result.get('session_id')),
            f'real agy acp session completed cleanly (outcome={live_result.get("outcome")}; '
            f'reply={one_line(live_result.get("last_agent_message") or "", 80)!r})',
        )
        say(
            len(mcp_calls) >= 1,
            f'real agy acp child invoked its own injected graphtraj MCP server (calls={one_line(mcp_calls, 160)})',
        )
        say(
            live_notices == [] and live_exec.requests() == [] and own_all_selected,
            f'real agy acp own graphtraj MCP calls produced zero pending permissions and zero parent_notice '
            f'(own_perms={len(own_perms)}, answers={one_line(perm_answers, 160)})',
        )
        live_summary.update({
            'outcome':            live_result.get('outcome'),
            'session_id':         live_result.get('session_id'),
            'model':              live_exec.model,
            'mcp_calls':          mcp_calls,
            'permission_events':  perm_events,
            'permission_answers': perm_answers,
            'parent_notices':     live_notices,
        })

    (evidence / 'item5-summary.json').write_text(
        json.dumps({
            'acp_auto': {'outcome': auto_outcome, 'notices': auto_notices, 'report': auto_report},
            'acp_plan': {'outcome': plan_outcome, 'notices': plan_notices, 'report': plan_report},
            'live_agy': live_summary,
        }, indent=1),
        encoding='utf-8',
    )
    return FAILED[0]


# --------------------------------------------------------------------------------------------------------------- item 6

def _prepare_accepted_task(
    proj: Path,
    gt: str,
    task_id: str,
    task_name: str,
    filename: str,
    content: str,
    env: dict[str, str],
) -> tuple[str, Path]:
    """Register one Task, commit a candidate on its Task branch, and record accepted awaiting-integration state."""
    from graphtraj.configuration.project_configuration import load_project_configuration
    from graphtraj.graph.delivery_worldline import append_project_worldline_event

    configuration = load_project_configuration(proj)
    scratch = proj / '.graphtraj' / 'probe-728'
    scratch.mkdir(parents=True, exist_ok=True)
    task_doc = {
        'task_id':              task_id,
        'task_name':            task_name,
        'source':               f'local:728-item6-{task_id}',
        'title':                f'item6 push probe {task_id}',
        'body':                 task_body(task_id, f'item6 push probe {task_id}', 'engineer'),
        'dependencies':         [],
        'dependency_artifacts': {},
        'schema_version':       2,
        'parent_id':            None,
        'disposition':          'active',
        'replaced_by':          [],
        'retirement_reason':    None,
    }
    task_file = scratch / f'task-{task_id}.yml'
    task_file.write_text(yaml.safe_dump(task_doc, sort_keys=False), encoding='utf-8')
    code, out, err = run([gt, 'task', 'register', '--task-file', task_file], proj, env=env)
    if code != 0:
        raise RuntimeError(f'task register {task_id} failed ({code}): {out + err}')

    dev_wt  = configuration.integration_worktree
    task_wt = configuration.agent_worktrees / f'{task_id}-{task_name}'
    branch  = f'agent/{task_id}-{task_name}'
    git(dev_wt, 'worktree', 'add', '-b', branch, str(task_wt), 'dev')
    (task_wt / filename).write_text(content, encoding='utf-8')
    git(task_wt, 'add', filename)
    git(task_wt, 'commit', '-q', '-m', f'item6 candidate {task_id}')
    candidate = git(task_wt, 'rev-parse', 'HEAD')

    ev_rel = f'.graphtraj/probe-728/accept-{task_id}.md'
    (proj / ev_rel).write_text(f'accepted {task_id} candidate {candidate}\n', encoding='utf-8')

    state    = configuration.state
    task_yml = state / 'tasks' / f'{task_id}-{task_name}' / 'task.yml'
    record = yaml.safe_load(task_yml.read_text(encoding='utf-8'))
    record.update({
        'status':              'awaiting-integration',
        'active_team_ordinal': 1,
        'worktree':            task_wt.relative_to(configuration.harness_root).as_posix(),
        'branch':              branch,
        'current_candidate':   candidate,
    })
    task_yml.write_text(yaml.safe_dump(record, sort_keys=False), encoding='utf-8')
    append_project_worldline_event(
        state,
        configuration.harness_root,
        {
            'event':               'team-round-accepted',
            'task_id':             task_id,
            'team_ordinal':        1,
            'candidate':           candidate,
            'caused_by_event_ids': [],
            'evidence_refs':       [ev_rel],
        },
    )
    return candidate, task_yml


def item6(ag_dir: str, evidence_dir: str, target_harness: str, rt_python: str, gt: str) -> int:
    """Verify Antigravity Main PATH/gh normalization and real CLI task_integrate controlled dev push."""
    from graphtraj.runtimes.antigravity.host import normalize_posix_path

    base     = Path(ag_dir) / 'item6'
    evidence = Path(evidence_dir)
    if base.exists():
        shutil.rmtree(base)
    base.mkdir(parents=True, exist_ok=True)
    evidence.mkdir(parents=True, exist_ok=True)

    # 1. Verify target <Harness>/.agents/plugins/graphtraj/mcp_config.json contains normalized env.PATH.
    target_mcp = Path(target_harness) / '.agents' / 'plugins' / 'graphtraj' / 'mcp_config.json'
    std_dirs = [
        d for d in (str(Path.home() / '.local' / 'bin'), '/opt/homebrew/bin', '/opt/homebrew/sbin', '/usr/local/bin')
        if Path(d).is_dir()
    ]
    if say(target_mcp.is_file(), f'target mcp_config.json exists at <Harness>/.agents/plugins/graphtraj/mcp_config.json'):
        mcp_doc  = json.loads(target_mcp.read_text(encoding='utf-8'))
        env_path = ((mcp_doc.get('mcpServers') or {}).get('graphtraj') or {}).get('env', {}).get('PATH', '')
        entries  = env_path.split(os.pathsep) if isinstance(env_path, str) and env_path else []
        missing  = [d for d in std_dirs if d not in entries]
        say(
            bool(env_path) and env_path == normalize_posix_path(env_path) and not missing,
            f'target mcp_config.json env.PATH is normalized and includes all existing standard POSIX bin dirs '
            f'({len(entries)} entries; missing={missing})',
        )

    # 2a. Under stripped PATH=/usr/bin:/bin, verify graphtraj.runtimes.antigravity.host serve normalizes PATH at startup.
    serve_proj = base / 'serve-proj'
    serve_proj.mkdir(parents=True, exist_ok=True)
    c_cfg, o_cfg, e_cfg = run(
        [rt_python, '-P', '-m', 'graphtraj.runtimes.antigravity.host', 'configuration',
         '--project', serve_proj, '--write', '--no-sidecar'],
        serve_proj,
    )
    say(c_cfg == 0, f'isolated antigravity.host configuration --write --no-sidecar exited {c_cfg}')
    serve_out   = base / 'serve-path.json'
    serve_probe = base / 'serve_probe.py'
    serve_probe.write_text(
        'import json, os, shutil, sys\n'
        'from pathlib import Path\n'
        'from graphtraj.runtimes.antigravity import host\n'
        'out_path = Path(sys.argv[1])\n'
        'cfg_path = Path(sys.argv[2])\n'
        'def capture_serve_mcp(*args, **kwargs):\n'
        '    out_path.write_text(json.dumps({\n'
        '        "path": os.environ.get("PATH", ""),\n'
        '        "gh": shutil.which("gh"),\n'
        '    }), encoding="utf-8")\n'
        'host.serve_mcp = capture_serve_mcp\n'
        'host.serve(cfg_path)\n',
        encoding='utf-8',
    )
    gh_cfg_dir = base / 'gh-config'
    gh_cfg_dir.mkdir(parents=True, exist_ok=True)
    stripped_env = {
        'HOME':          os.environ['HOME'],
        'PATH':          '/usr/bin:/bin',
        'TMPDIR':        os.environ.get('TMPDIR', '/tmp'),
        'GH_CONFIG_DIR': str(gh_cfg_dir),
    }
    c_srv, o_srv, e_srv = run(
        [rt_python, '-I', serve_probe, serve_out, serve_proj / '.graphtraj' / 'antigravity-host' / 'config.json'],
        serve_proj,
        env=stripped_env,
    )
    srv_data = json.loads(serve_out.read_text(encoding='utf-8')) if serve_out.is_file() else {}
    srv_entries = (srv_data.get('path') or '').split(os.pathsep)
    srv_missing = [d for d in std_dirs if d not in srv_entries]
    say(
        c_srv == 0
        and srv_entries[:2] == ['/usr/bin', '/bin']
        and srv_data.get('path') == normalize_posix_path(srv_data.get('path', ''))
        and not srv_missing
        and bool(srv_data.get('gh')),
        f'antigravity.host serve normalizes stripped PATH=/usr/bin:/bin at startup and resolves gh '
        f'(entries={len(srv_entries)}, gh_found={bool(srv_data.get("gh"))})',
    )

    # 2b. Under stripped PATH=/usr/bin:/bin, verify github_backup.gh_api resolves and invokes real gh binary.
    gh_probe_code = (
        'import json, os, shutil, subprocess\n'
        'from graphtraj.graph import github_backup\n'
        'which_bare = shutil.which("gh")\n'
        'resolved   = github_backup._gh_executable()\n'
        'ver        = subprocess.run([resolved, "--version"], capture_output=True, text=True, check=False)\n'
        'err_text   = ""\n'
        'try:\n'
        '    github_backup.gh_api("127.0.0.1:1", "GET", "meta")\n'
        'except github_backup.RemoteError as error:\n'
        '    err_text = str(error)\n'
        'print(json.dumps({\n'
        '    "which_bare": which_bare,\n'
        '    "resolved_is_exec": os.path.isfile(resolved) and os.access(resolved, os.X_OK),\n'
        '    "version_rc": ver.returncode,\n'
        '    "version_line": (ver.stdout.splitlines()[0] if ver.stdout else ""),\n'
        '    "api_error": err_text,\n'
        '}))\n'
    )
    c_gh, o_gh, e_gh = run([rt_python, '-I', '-c', gh_probe_code], base, env=stripped_env)
    gh_data = json.loads(o_gh) if c_gh == 0 and o_gh.strip().startswith('{') else {}
    api_err = str(gh_data.get('api_error') or '')
    say(
        c_gh == 0
        and gh_data.get('resolved_is_exec') is True
        and gh_data.get('version_rc') == 0
        and 'gh version' in str(gh_data.get('version_line') or '')
        and bool(api_err)
        and 'No such file or directory' not in api_err
        and 'FileNotFoundError' not in api_err,
        f'github_backup.gh_api resolves and invokes real gh under stripped PATH=/usr/bin:/bin '
        f'(bare_which={gh_data.get("which_bare")}; {gh_data.get("version_line")}; err={one_line(api_err, 120)})',
    )

    # Also verify full offline JSON round-trip via ~/.local/bin/gh fallback under stripped PATH=/usr/bin:/bin.
    iso_home = base / 'gh-iso-home'
    fake_bin = iso_home / '.local' / 'bin'
    fake_bin.mkdir(parents=True, exist_ok=True)
    fake_gh = fake_bin / 'gh'
    fake_gh.write_text(
        f'#!{rt_python}\n'
        'import json, sys\n'
        'print(json.dumps({"ok": True, "argv": sys.argv[1:]}))\n',
        encoding='utf-8',
    )
    fake_gh.chmod(0o755)
    c_stub, o_stub, e_stub = run(
        [
            rt_python, '-I', '-c',
            'import json, shutil; from graphtraj.graph import github_backup; '
            'print(json.dumps({"bare": shutil.which("gh"), '
            '"resp": github_backup.gh_api("github.com", "GET", "repos/owner/repo/issues/1")}))',
        ],
        base,
        env={'HOME': str(iso_home), 'PATH': '/usr/bin:/bin', 'TMPDIR': os.environ.get('TMPDIR', '/tmp')},
    )
    stub_data = json.loads(o_stub) if c_stub == 0 and o_stub.strip().startswith('{') else {}
    say(
        c_stub == 0
        and stub_data.get('bare') is None
        and stub_data.get('resp') == {
            'ok':   True,
            'argv': ['api', '--hostname', 'github.com', '--method', 'GET', 'repos/owner/repo/issues/1'],
        },
        f'github_backup.gh_api offline JSON round-trip via ~/.local/bin/gh under stripped PATH succeeded',
    )

    # 3. Real CLI graphtraj task integrate --push-remote origin against isolated project + local bare origin.
    from graphtraj.configuration.project_configuration import load_project_configuration

    proj      = base / 'integrate-proj'
    bare      = base / 'origin.git'
    roles_doc = {'roles': {'engineer': {'runtime': 'codex', 'model': 'm-probe'}}, 'role_tree': {'engineer': {}}}
    say(init_project_repo(proj, gt, roles_doc, register_task=False), 'initialized isolated project for item6 task_integrate push')

    proj_cfg = load_project_configuration(proj)
    dev_wt   = proj_cfg.integration_worktree
    dev_rel  = dev_wt.relative_to(proj_cfg.harness_root).as_posix()
    bare.mkdir(parents=True, exist_ok=True)
    git(bare, 'init', '--bare', '-q')
    git(dev_wt, 'remote', 'add', 'origin', str(bare))
    git(dev_wt, 'push', '-q', 'origin', 'refs/heads/dev:refs/heads/dev')
    git(dev_wt, 'tag', 'v0.0.0-unpushed')
    initial_remote_dev = git(bare, 'rev-parse', 'refs/heads/dev')

    env_clean = clean_host_env()
    cand1, task1_yml = _prepare_accepted_task(
        proj, gt, '1', 'push-ok', 'DELIVERED_1.txt', 'task 1 delivered\n', env_clean,
    )

    # Boundary A: --push-worktree without --push-remote rejected before mutation.
    c_wt, o_wt, e_wt = run(
        [gt, 'task', 'integrate', '--task-id', '1',
         '--push-worktree', dev_rel, '--', rt_python, '-c', 'pass'],
        proj, env=env_clean,
    )
    say(
        c_wt != 0
        and yaml.safe_load(task1_yml.read_text(encoding='utf-8'))['status'] == 'awaiting-integration'
        and git(bare, 'rev-parse', 'refs/heads/dev') == initial_remote_dev,
        f'CLI rejects --push-worktree without --push-remote before mutation (exit={c_wt}; {one_line(o_wt + e_wt, 120)})',
    )

    # Boundary B: unconfigured remote rejected before mutation.
    c_bad, o_bad, e_bad = run(
        [gt, 'task', 'integrate', '--task-id', '1',
         '--push-remote', 'no-such-remote', '--', rt_python, '-c', 'pass'],
        proj, env=env_clean,
    )
    say(
        c_bad != 0
        and yaml.safe_load(task1_yml.read_text(encoding='utf-8'))['status'] == 'awaiting-integration'
        and git(bare, 'rev-parse', 'refs/heads/dev') == initial_remote_dev,
        f'CLI rejects unconfigured --push-remote before mutation (exit={c_bad}; {one_line(o_bad + e_bad, 120)})',
    )

    # Positive: real CLI graphtraj task integrate --push-remote origin fast-forwards refs/heads/dev.
    c_ok, o_ok, e_ok = run(
        [gt, 'task', 'integrate', '--task-id', '1',
         '--push-remote', 'origin', '--', rt_python, '-c', 'pass'],
        proj, env=env_clean,
    )
    doc_ok = yaml.safe_load(o_ok) if c_ok == 0 and o_ok.strip() else {}
    dev_head_1    = git(dev_wt, 'rev-parse', 'HEAD')
    remote_head_1 = git(bare, 'rev-parse', 'refs/heads/dev')
    remote_tags   = git(bare, 'tag', '-l')
    c_main, _, _  = run(['git', '--git-dir', bare, 'show-ref', '--verify', 'refs/heads/main'], base)
    say(
        c_ok == 0
        and doc_ok.get('status') == 'integrated'
        and doc_ok.get('push') == {
            'outcome':  'pushed',
            'remote':   'origin',
            'branch':   'dev',
            'worktree': dev_rel,
            'commit':   dev_head_1,
        }
        and remote_head_1 == dev_head_1
        and remote_tags == ''
        and c_main != 0,
        f'real CLI task integrate --push-remote origin fast-forwarded refs/heads/dev (outcome=pushed; '
        f'head={dev_head_1[:10]}; tags_pushed=none; main_pushed=False)',
    )

    # Boundary C: non-fast-forward remote failure preserves local task-integrated while returning push.outcome == "failed".
    cand2, task2_yml = _prepare_accepted_task(
        proj, gt, '2', 'push-nff', 'DELIVERED_2.txt', 'task 2 delivered\n', env_clean,
    )
    other_clone = base / 'other-clone'
    git(base, 'clone', '-q', str(bare), str(other_clone))
    git(other_clone, 'checkout', '-q', 'dev')
    (other_clone / 'REMOTE_DIVERGED.txt').write_text('diverged remote commit\n', encoding='utf-8')
    git(other_clone, 'add', 'REMOTE_DIVERGED.txt')
    git(other_clone, 'commit', '-q', '-m', 'remote diverged dev')
    git(other_clone, 'push', '-q', 'origin', 'refs/heads/dev:refs/heads/dev')
    remote_diverged = git(bare, 'rev-parse', 'refs/heads/dev')

    c_nff, o_nff, e_nff = run(
        [gt, 'task', 'integrate', '--task-id', '2',
         '--push-remote', 'origin', '--', rt_python, '-c', 'pass'],
        proj, env=env_clean,
    )
    doc_nff    = yaml.safe_load(o_nff) if c_nff == 0 and o_nff.strip() else {}
    dev_head_2 = git(dev_wt, 'rev-parse', 'HEAD')
    push_nff   = doc_nff.get('push') or {}
    say(
        c_nff == 0
        and doc_nff.get('status') == 'integrated'
        and yaml.safe_load(task2_yml.read_text(encoding='utf-8'))['status'] == 'integrated'
        and push_nff.get('outcome') == 'failed'
        and push_nff.get('remote') == 'origin'
        and push_nff.get('branch') == 'dev'
        and push_nff.get('commit') == dev_head_2
        and bool(push_nff.get('error'))
        and git(bare, 'rev-parse', 'refs/heads/dev') == remote_diverged,
        f'non-fast-forward remote failure preserved local task-integrated and returned push.outcome="failed" '
        f'(error={one_line(push_nff.get("error") or "", 120)})',
    )

    (evidence / 'item6-summary.json').write_text(
        json.dumps({
            'serve_path_entries': len(srv_entries),
            'gh_probe':           gh_data,
            'integrate_pushed':   doc_ok,
            'integrate_nff':      doc_nff,
        }, indent=1),
        encoding='utf-8',
    )
    return FAILED[0]


def main() -> int:
    command, arguments = sys.argv[1], sys.argv[2:]
    if command == 'item1':
        return item1(*arguments)
    if command == 'item2':
        return item2(*arguments)
    if command == 'item2_real':
        return item2_real(*arguments)
    if command == 'item3':
        return item3(*arguments)
    if command == 'item4':
        return item4(*arguments)
    if command == 'item5':
        return item5(*arguments)
    if command == 'item6':
        return item6(*arguments)
    raise SystemExit(f'unknown subcommand {command}')


if __name__ == '__main__':
    sys.exit(main())
