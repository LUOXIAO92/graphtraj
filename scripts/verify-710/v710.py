"""Task 710 real-host helper, run by steps.zsh with <RT>/bin/python -I. Every subcommand prints FACT/CHECK-ready lines
and exits non-zero when its own check fails. Only the isolated projects and the evidence directory are written."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import yaml

MARK = '.made-by-verify-710'
ROLE_GROUP, ROLE_NAME = 'probe710', 'engineer'
ROLE = f'{ROLE_GROUP}.{ROLE_NAME}'


def run(argv, cwd, timeout=120, stdin=None):
    """Run one command in a clean child environment inherited from steps.zsh; return (code, stdout, stderr)."""
    done = subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, text=True, timeout=timeout, input=stdin)
    return done.returncode, done.stdout, done.stderr


def git(cwd, *arguments):
    code, out, err = run(['git', '-c', 'user.name=verify-710', '-c', 'user.email=verify-710@invalid', *arguments], cwd)
    if code:
        raise SystemExit(f'git {" ".join(arguments)}: {err.strip()}')
    return out.strip()


def one_line(text, limit=240):
    return ' '.join(str(text).split())[:limit]


def body(task_id, rounds, title):
    return ('---\ndifficulty: low\ndifficulty_reason: 710 probe\nexecution_budget:\n  estimated_minutes:\n'
            f'    total: 15\n  estimation_note: 710 probe\n  planned_sessions:\n    {ROLE_NAME}: 1\n'
            f'  correction_rounds: {rounds}\n  on_exceed: Notify the caller\n---\n# {title}\n\n'
            f'710 probe Task {task_id}; the launch instruction says what to deliver.\n')


def task_document(task_id, dependencies, artifacts, rounds=0, title=None):
    document = {'task_id': task_id, 'task_name': f'probe-{task_id}', 'source': f'local:710-{task_id}',
                'title': title or f'probe {task_id}', 'body': body(task_id, rounds, title or f'probe {task_id}'),
                'dependencies': dependencies, 'schema_version': 2, 'parent_id': None, 'disposition': 'active',
                'replaced_by': [], 'retirement_reason': None}
    if artifacts is not None:
        document['dependency_artifacts'] = artifacts
    return document


def work(project):
    directory = Path(project) / '.graphtraj' / 'probe-710'
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def register(project, gt, document, ready=False):
    """Register one Task through the public CLI (and set it ready); return (code, text)."""
    directory = work(project)
    path = directory / f'register-{document["task_id"]}-{time.time_ns()}.yml'
    path.write_text(yaml.safe_dump(document, sort_keys=False, allow_unicode=True))
    code, out, err = run([gt, 'task', 'register', '--task-file', path], project)
    if code or not ready:
        return code, out + err
    (directory / 'evidence.md').write_text('710 probe.\n')
    state = directory / f'state-{document["task_id"]}.yml'
    state.write_text(yaml.safe_dump({'task_id': document['task_id'], 'status': 'ready', 'active_team_ordinal': None,
                                     'worktree': None, 'branch': None, 'current_candidate': None,
                                     'caused_by_event_ids': [], 'evidence_refs': ['.graphtraj/probe-710/evidence.md']}))
    code, out2, err2 = run([gt, 'task', 'update', '--state-file', state], project)
    return code, out + err + out2 + err2


def graph(project, gt, *extra):
    code, out, err = run([gt, 'task', 'graph', '--view', 'full', *extra], project)
    if code:
        raise SystemExit(f'task graph exit {code}: {one_line(out + err)}')
    return yaml.safe_load(out)


# ---------------------------------------------------------------------------------------------------------- prepare
def prepare(project, object_format, model, gt):
    """A single repository that COMMITS its .graphtraj/config.yml and roles.yml (default paths.docs), then setup."""
    from graphtraj.configuration.project_configuration import default_configuration_content
    from graphtraj.workspace.project_files import GRAPHTRAJ_IGNORE

    root = Path(project)
    git(root, 'init', '-q', '--initial-branch=main', f'--object-format={object_format}')
    (root / 'README.md').write_text('# 710 isolated single repository\n')
    (root / '.gitignore').write_text(MARK + '\n')
    data = root / '.graphtraj'
    data.mkdir(exist_ok=True)
    config = yaml.safe_load(default_configuration_content(root, root)) or {}
    config.setdefault('task_graph', {})['exempt_tasks'] = ['1', '2', '3', '4']
    (data / 'config.yml').write_text(yaml.safe_dump(config, sort_keys=False))
    (data / 'roles.yml').write_text(yaml.safe_dump({
        'roles': {ROLE_GROUP: {ROLE_NAME: {'runtime': 'claude', 'model': model, 'reports': ['engineer.md']}}},
        'role_tree': {ROLE: {}}}, sort_keys=False))
    (data / '.gitignore').write_text(GRAPHTRAJ_IGNORE)
    git(root, 'add', '.')
    git(root, 'commit', '-q', '-m', 'isolated 710 project with committed GraphTraj configuration')
    code, out, err = run([gt, 'setup'], root, stdin='y\n' * 4)
    tracked = git(root, 'ls-files', '.graphtraj')
    print(f'setup exit {code}: {one_line((out + err).strip().splitlines()[-1] if (out + err).strip() else "")}')
    print(f'committed: {" ".join(tracked.split())}; paths.docs {config.get("paths", {}).get("docs")}; '
          f'object format {git(root, "rev-parse", "--show-object-format")}')
    ok = code == 0 and {'.graphtraj/config.yml', '.graphtraj/roles.yml'} <= set(tracked.split())
    return 0 if ok and config.get('paths', {}).get('docs') == '.graphtraj/docs' else 1


# ----------------------------------------------------------------------------------------------------------- layout
def layout(project, gt):
    from types import SimpleNamespace

    from graphtraj.teams.team_round import prepare_task_worktree
    from graphtraj.workspace.runner_project import discover_project, discover_project_root

    root = Path(project).resolve()
    rc = 0
    project_record = discover_project(root)
    integration = root / '.graphtraj' / '.agent-worktrees' / 'dev'
    worktree = prepare_task_worktree(project_record, SimpleNamespace(task_id='9', task_name='layout-probe'))
    try:
        (worktree / 'src').mkdir(exist_ok=True)
        for where in (root, integration, worktree, worktree / 'src'):
            found = discover_project_root(where)
            good = found == root
            rc |= not good
            print(f'{"PASS" if good else "FAIL"} discover_project_root({where.relative_to(root)}) == {found}')
        checked_out = (worktree / '.graphtraj' / 'config.yml').is_file() and (worktree / '.graphtraj' / 'roles.yml').is_file()
        rc |= not checked_out
        print(f'{"PASS" if checked_out else "FAIL"} the Task Worktree checks out the committed .graphtraj/config.yml and roles.yml')
        for where in (worktree, integration):
            link = where / 'docs'
            absent = not link.exists() and not link.is_symlink()
            rc |= not absent
            print(f'{"PASS" if absent else "FAIL"} no {link.relative_to(root)} link or directory was created')
        exclude = Path(git(worktree, 'rev-parse', '--git-path', 'info/exclude'))
        exclude = exclude if exclude.is_absolute() else worktree / exclude
        text = exclude.read_text() if exclude.is_file() else ''
        clean = not re.search(r'(^|\n)/?docs/?(\n|$)', text)
        rc |= not clean
        print(f'{"PASS" if clean else "FAIL"} the Worktree exclude does not hide docs/')
        docs = (root / '.graphtraj' / 'docs').is_dir()
        rc |= not docs
        print(f'{"PASS" if docs else "FAIL"} setup created the configured documents directory .graphtraj/docs')
        # Outside a Session the CLI reads the project of its working directory (not part of the spec's root discovery);
        # recorded as facts only.
        for where in (integration, worktree, worktree / 'src'):
            code, out, err = run([gt, 'task', 'graph', '--view', 'full'], where)
            ids = [str(t['task_id']) for t in (yaml.safe_load(out) or {}).get('tasks') or []] if code == 0 else []
            print(f'FACT CLI task graph outside a Session in {where.relative_to(root)}: exit {code}, Tasks {ids}'
                  f'{"" if code == 0 else "; " + one_line(out + err, 160)}')
        code, out, err = run([gt, 'task', 'graph', '--details', '77'], root)
        message = one_line(out + err)
        unquoted = code != 0 and 'Task 77 is not registered' in message and "'Task 77" not in message
        rc |= not unquoted
        print(f'{"PASS" if unquoted else "FAIL"} unknown Task message is unquoted: {message[:160]}')
    finally:
        run(['git', 'worktree', 'remove', '--force', worktree], root)
        run(['git', 'branch', '-D', git(root, 'branch', '--list', '*9-layout-probe*', '--format=%(refname:short)') or 'none'], root)
    return rc


# ------------------------------------------------------------------------------------------------------------- gate
VALID = 'graftling 0.14.2 wheel "py3" [any] <x> | tag'


def gate(project, gt, evidence):
    from graphtraj.graph.github_backup import _progress

    root = Path(project)
    rc = 0
    code, text = register(root, gt, task_document('1', [], {}), ready=True)
    rc |= code != 0
    print(f'{"PASS" if code == 0 else "FAIL"} Task 1 (no dependencies, dependency_artifacts {{}}) registered: {one_line(text, 120)}')
    cases = [('missing', None, 'dependency_artifacts'), ('key-mismatch', {'7': 'graftling 0.14.2 wheel'}, 'dependency_artifacts'),
             ('ok', {'1': 'ok'}, 'dependency_artifacts.1'), ('none', {'1': 'none'}, 'dependency_artifacts.1'),
             ('issue-ref', {'1': '#12'}, 'dependency_artifacts.1'), ('ordering', {'1': 'run after 1'}, 'dependency_artifacts.1'),
             ('multi-line', {'1': 'graftling wheel\nand tag'}, 'dependency_artifacts.1'),
             ('over-80', {'1': 'graftling 0.14.2 wheel ' + 'x' * 70}, 'dependency_artifacts.1')]
    for name, artifacts, field in cases:
        code, text = register(root, gt, task_document('2', ['1'], artifacts))
        refused = code != 0 and field in text
        rc |= not refused
        print(f'{"PASS" if refused else "FAIL"} task_register refuses {name} naming {field}: exit {code}; {one_line(text, 200)}')
    ids = [str(t['task_id']) for t in graph(root, gt)['tasks']]
    rc |= '2' in ids
    print(f'{"PASS" if "2" not in ids else "FAIL"} nothing was written by the refused registrations: Tasks {ids}')
    code, text = register(root, gt, task_document('2', ['1'], {'1': VALID}))
    rc |= code != 0
    print(f'{"PASS" if code == 0 else "FAIL"} task_register accepts a valid artifact {VALID!r}: exit {code}; {one_line(text, 120)}')
    code, text = register(root, gt, task_document('3', ['1', '2'], {'1': 'graftling 0.14.2 wheel', '2': 'docs/710-gate.md report'}))
    rc |= code != 0
    print(f'{"PASS" if code == 0 else "FAIL"} Task 3 with two artifacts registered: exit {code}')
    # task_revise: the same refusals through a product-preserving revision of Task 2, then a valid revision.
    def revise(artifacts, dry):
        current = graph(root, gt, '--details', '2')['details']['2']
        task = {k: current[k] for k in ('task_id', 'task_name', 'source', 'title', 'body', 'dependencies', 'schema_version',
                                        'parent_id', 'disposition', 'replaced_by', 'retirement_reason', 'current_definition')}
        task['dependency_artifacts'] = artifacts
        path = work(root) / f'revise-{time.time_ns()}.yml'
        path.write_text(yaml.safe_dump({'product_preserving': True, 'caused_by_event_ids': [], 'dry_run': dry,
                                        'evidence_refs': ['.graphtraj/probe-710/evidence.md'], 'tasks': [task]}, sort_keys=False))
        code, out, err = run([gt, 'task', 'revise', '--revision-file', path], root)
        return code, out + err

    for name, artifacts, field in [('missing key', {}, 'dependency_artifacts'), ('ok', {'1': 'ok'}, 'dependency_artifacts.1'),
                                   ('ordering', {'1': 'run after 1'}, 'dependency_artifacts.1'),
                                   ('placeholder', {'1': 'placeholder'}, 'dependency_artifacts.1')]:
        code, text = revise(artifacts, False)
        refused = code != 0 and field in text
        rc |= not refused
        print(f'{"PASS" if refused else "FAIL"} task_revise refuses {name} naming {field}: exit {code}; {one_line(text, 200)}')
    code, text = revise({'1': VALID + ' v2'}, False)
    rc |= code != 0
    print(f'{"PASS" if code == 0 else "FAIL"} task_revise accepts a valid artifact: exit {code}; {one_line(text, 160)}')
    full = graph(root, gt, '--details', '2', '--details', '3')
    (Path(evidence) / 'graph.yml').write_text(yaml.safe_dump(full, sort_keys=False, allow_unicode=True))
    code, out, err = run([gt, 'task', 'graph'], root)   # the default view carries the edges
    current_view = yaml.safe_load(out) if code == 0 else {}
    (Path(evidence) / 'graph-current.yml').write_text(out + err)
    edges = [(str(e['source']), str(e['target']), e.get('artifact')) for e in current_view.get('edges') or [] if e.get('kind') == 'dependency']
    want = {('1', '2', VALID + ' v2'), ('1', '3', 'graftling 0.14.2 wheel'), ('2', '3', 'docs/710-gate.md report')}
    good = want <= set(edges)
    rc |= not good
    print(f'{"PASS" if good else "FAIL"} task_graph dependency edges carry artifact: {edges}')
    records = {str(t['task_id']): {'title': t['title'], 'status': t['status'], 'disposition': t['disposition'],
                                   'dependencies': [str(d) for d in t['dependencies']],
                                   'dependency_artifacts': full['details'].get(str(t['task_id']), t).get('dependency_artifacts') or {}}
               for t in full['tasks']}
    lines = _progress(records, ['1', '2', '3'])
    (Path(evidence) / 'mermaid.md').write_text('\n'.join(lines) + '\n')
    edge = next((line for line in lines if line.strip().startswith('T1 -->') and line.strip().endswith('T2')), '')
    escaped = ('T1 -->|"graftling 0.14.2 wheel #quot;py3#quot; #91;any#93; #lt;x#gt; #124; tag v2"| T2' == edge.strip())
    rc |= not escaped
    print(f'{"PASS" if escaped else "FAIL"} backup Mermaid labels the edge with escaping: {edge.strip()}')
    print(f'FACT Mermaid edges: {[line.strip() for line in lines if "-->" in line]}')
    return rc


# ---------------------------------------------------------------------------------------------------------- workers
def worldline(project):
    from graphtraj.configuration.project_configuration import load_project_configuration
    from graphtraj.graph.delivery_worldline import read_worldline

    configuration = load_project_configuration(Path(project).resolve())
    return read_worldline(configuration.state, configuration.harness_root), configuration


def instruction(sha256, rt_bin):
    forty = ('\n2. Before committing, call the GraphTraj MCP tool `tasks` with action execute, feature submit_result and '
             'arguments {"commit": "' + 'a' * 40 + '", "result_refs": ["docs/710-worker.md"], "completion": "40-hex probe"}. '
             'It must be refused. Copy its exact refusal text into the file under a line `REFUSAL-40:`.' if sha256 else '')
    return (
        'You are the Task 710 probe Worker in an isolated repository. Do exactly these steps and nothing else.\n'
        f'1. In your shell run `{rt_bin}/graphtraj --version` and `{rt_bin}/python -c "import sys, encodings; '
        'print(sys.prefix, sys.base_prefix)"` (the graphtraj CLI must run inside your sandbox; do not work around a '
        'failure). Keep both outputs verbatim, including any error.'
        + forty +
        '\n3. Create the file docs/710-worker.md at the top of your Worktree (the repository docs/ directory, NOT '
        '.graphtraj/docs) with the first line `WORKER-710`, then the two command outputs' + (' and the REFUSAL-40 line' if sha256 else '')
        + '. `git add docs/710-worker.md` and commit it.\n'
        '4. Call the GraphTraj MCP tool `tasks` (never the shell CLI for this) with action execute, feature submit_result and '
        'arguments {"commit": <your new HEAD>, "result_refs": ["docs/710-worker.md"], "evidence_refs": ["docs/710-worker.md"], '
        '"completion": "710 probe delivered", "unresolved": []}.\n'
        '5. Reply with one line SUBMITTED-710 and end your turn. Later messages from your parent may ask for one more '
        'action; do exactly what they ask.')


def swarm(project, gt, sha256, rt_bin, evidence):
    path = Path(evidence) / 'swarm.yml'
    path.write_text(yaml.safe_dump({'tasks': [{'task_id': '1', 'task_name': 'probe-1', 'role': ROLE,
                                               'instruction': instruction(sha256 == 'sha256', rt_bin)}]}, sort_keys=False))
    code, out, err = run([gt, 'delivery', '--swarm-input', path], project, timeout=180)
    (Path(evidence) / 'swarm-output.txt').write_text(out + err)
    alias = ''
    try:
        document = yaml.safe_load(out) or {}
        found = []

        def walk(value):
            if isinstance(value, dict):
                if isinstance(value.get('alias'), str):
                    found.append(value['alias'])
                for item in value.values():
                    walk(item)
            elif isinstance(value, list):
                for item in value:
                    walk(item)
        walk(document)
        alias = found[0] if found else ''
    except yaml.YAMLError:
        pass
    (Path(evidence) / 'alias').write_text(alias)
    print(f'swarm exit {code}; alias {alias or "-"}; {one_line(out + err, 300)}')
    return 0 if code == 0 and alias else 1


def mcp_processes(seen):
    """Sample the Worker's GraphTraj MCP server processes: start folder and GRAPHTRAJ_* environment names."""
    code, out, _ = run(['/usr/bin/pgrep', '-f', 'graphtraj.runtimes.claude.mcp|graphtraj-mcp'], '/', timeout=10)
    for pid in out.split():
        if pid in seen:
            continue
        _, cwd, _ = run(['/usr/sbin/lsof', '-a', '-p', pid, '-d', 'cwd', '-Fn'], '/', timeout=10)
        _, env, _ = run(['/bin/ps', '-E', '-ww', '-o', 'command=', '-p', pid], '/', timeout=10)
        folder = next((line[1:] for line in cwd.splitlines() if line.startswith('n')), '')
        if not env.strip():
            continue
        seen[pid] = {'cwd': folder, 'env_names': sorted(set(re.findall(r'\b(GRAPHTRAJ_[A-Z_]+|GRAFTLING_[A-Z_]+)=', env))),
                     'command': one_line(env.split(' GRAPHTRAJ_')[0], 160)}


def wait_submission(project, timeout, evidence, after=0):
    seen = {}
    deadline = time.time() + timeout
    while time.time() < deadline:
        mcp_processes(seen)
        events, _ = worldline(project)
        submitted = [e for e in events if e['event'] == 'result-submitted' and e.get('task_id') == '1']
        if len(submitted) > after:
            (Path(evidence) / 'mcp-processes.json').write_text(json.dumps(seen, indent=1))
            return submitted[-1], seen
        time.sleep(3)
    (Path(evidence) / 'mcp-processes.json').write_text(json.dumps(seen, indent=1))
    return None, seen


def worker(project, timeout, evidence, sha256):
    root = Path(project).resolve()
    rc = 0
    submission, seen = wait_submission(root, timeout, evidence)
    if submission is None:
        print(f'FAIL no result-submitted for Task 1 within {timeout} s')
        return 1
    (Path(evidence) / 'submission.json').write_text(json.dumps(submission, indent=1))
    candidate = submission['candidate']
    print(f'PASS submit_result recorded through the host-bound MCP channel: submission {submission["event_id"]}, '
          f'alias {submission["alias"]}, candidate {candidate}')
    mapping_files = list((root / '.graphtraj').rglob(f'sessions/{submission["alias"]}/mapping.yml'))
    mapping = yaml.safe_load(mapping_files[0].read_text()) if mapping_files else {}
    worktree = Path(mapping.get('worktree_path') or '')
    print(f'FACT Worker Worktree {worktree}')
    files = git(root, 'show', '--name-only', '--format=', candidate).split()
    content = git(root, 'show', f'{candidate}:docs/710-worker.md') if 'docs/710-worker.md' in files else ''
    (Path(evidence) / 'docs-710-worker.md').write_text(content)
    good = content.startswith('WORKER-710')
    rc |= not good
    print(f'{"PASS" if good else "FAIL"} the candidate commits docs/710-worker.md under <worktree>/docs/: files {files}')
    healthy = '0.15.0' in content and 'Failed to import encodings' not in content and 'Fatal Python error' not in content
    rc |= not healthy
    print(f'{"PASS" if healthy else "FAIL"} the graphtraj CLI ran in the Worker sandbox (graphtraj 0.15.0, no "Failed to import encodings"): '
          f'{one_line(content, 300)}')
    oid = len(candidate) == (64 if sha256 == 'sha256' else 40)
    rc |= not oid
    print(f'{"PASS" if oid else "FAIL"} candidate is a full {sha256} OID ({len(candidate)} hex)')
    if sha256 == 'sha256':
        refused = 'REFUSAL-40:' in content and 'full Git commit' in content
        rc |= not refused
        print(f'{"PASS" if refused else "FAIL"} a 40-hex OID was refused in the SHA-256 repository: '
              f'{one_line(content[content.find("REFUSAL-40:"):], 200) if "REFUSAL-40:" in content else "no REFUSAL-40 line"}')
    folders = {pid: item['cwd'] for pid, item in seen.items()}
    names = sorted({name for item in seen.values() for name in item['env_names']})
    print(f'FACT GraphTraj MCP server processes seen: {len(seen)}; start folders {sorted(set(folders.values()))}; GRAPHTRAJ_/GRAFTLING_ env names {names}')
    no_cwd = bool(seen) and not any('CWD' in name for name in names)
    rc |= not no_cwd
    print(f'{"PASS" if no_cwd else "FAIL"} no cwd environment variable passed to the MCP server ({"sampled" if seen else "no MCP process sampled"})')
    outside = bool(folders) and all(not (f == str(root) or f.startswith(str(root) + '/')) for f in folders.values())
    rc |= not outside
    print(f'{"PASS" if outside else "FAIL"} the MCP start folder is outside the project, so the host binding (not the start folder) scoped submit_result')
    return rc


def report_text(project, alias):
    return '\n'.join(p.read_text(errors='replace') for p in Path(project).resolve().joinpath('.graphtraj').rglob('engineer.md'))


def message(project, sub, feature, alias, text, evidence, marker, timeout):
    request = json.dumps({'action': 'execute', 'feature': feature, 'arguments': {'agent': alias, 'message': text}})
    code, out, err = run([sub, request], project, timeout=120)
    (Path(evidence) / f'{feature}.txt').write_text(out + err)
    print(f'subagents {feature} exit {code}: {one_line(out + err, 200)}')
    if code:
        return 1
    deadline = time.time() + timeout
    while time.time() < deadline:
        if marker in report_text(project, alias):
            print(f'PASS the Worker acted on the {feature} message: its report engineer.md holds {marker}')
            return 0
        time.sleep(3)
    print(f'FAIL no {marker} in the Worker report within {timeout} s')
    return 1


def budget(project, gt, evidence):
    events, configuration = worldline(project)
    submission = [e for e in events if e['event'] == 'result-submitted' and e.get('task_id') == '1'][-1]
    usage_file = next((configuration.state / 'tasks').glob('1-*/execution-budget.yml'))
    before = yaml.safe_load(usage_file.read_text())
    argv = [gt, 'delivery', 'decide-result', '--submission-id', submission['event_id'], '--commit', submission['candidate'],
            '--decision', 'rejected', '--reason', '710 correction-round probe: please rework']
    for ref in submission['evidence_refs']:
        argv += ['--evidence-ref', ref]
    rc = 0
    counts = []
    for attempt in (1, 2):
        code, out, err = run(argv, project)
        usage = yaml.safe_load(usage_file.read_text())
        counts.append(usage['corrections'])
        print(f'decide-result rejected (attempt {attempt}) exit {code}: {one_line(out + err, 160)}; corrections {usage["corrections"]}')
        rc |= code != 0
    (Path(evidence) / 'execution-budget.yml').write_text(usage_file.read_text())
    good = counts == [before['corrections'] + 1, before['corrections'] + 1]
    rc |= not good
    print(f'{"PASS" if good else "FAIL"} one rejection counts exactly 1 and the idempotent repeat counts 0: {before["corrections"]} -> {counts}')
    notices = [n for n in usage['parent_notices'] if str(n.get('key', '')).startswith('correction_rounds:')]
    one = len(notices) == 1 and (notices[0].get('delivered') or notices[0].get('channel_written'))
    rc |= not one
    print(f'{"PASS" if one else "FAIL"} exceeding correction_rounds 0 recorded exactly one delivered notice: '
          f'{[(n.get("key"), n.get("delivered"), n.get("channel_written")) for n in notices]}')
    return rc


def integrate(project, gt, evidence):
    from graphtraj.workspace.git_repository import is_full_commit_oid, repository_object_format

    root = Path(project).resolve()
    events, configuration = worldline(root)
    submission = [e for e in events if e['event'] == 'result-submitted' and e.get('task_id') == '1'][-1]
    rc = 0
    wrong = [gt, 'delivery', 'decide-result', '--submission-id', submission['event_id'], '--commit', submission['candidate'][:40],
             '--decision', 'accepted', '--reason', '40-hex probe']
    code, out, err = run(wrong + [a for ref in submission['evidence_refs'] for a in ('--evidence-ref', ref)], root)
    rc |= code == 0
    print(f'{"PASS" if code else "FAIL"} decide-result refuses the 40-hex prefix of the 64-hex candidate: exit {code}; {one_line(out + err, 160)}')
    argv = [gt, 'delivery', 'decide-result', '--submission-id', submission['event_id'], '--commit', submission['candidate'],
            '--decision', 'accepted', '--reason', '710 SHA-256 probe accepted']
    code, out, err = run(argv + [a for ref in submission['evidence_refs'] for a in ('--evidence-ref', ref)], root)
    rc |= code != 0
    print(f'{"PASS" if code == 0 else "FAIL"} decide-result accepted: exit {code}; {one_line(out + err, 160)}')
    status = ''
    for _ in range(60):
        status = next(str(t['status']) for t in graph(root, gt)['tasks'] if str(t['task_id']) == '1')
        if status == 'awaiting-integration':
            break
        time.sleep(2)
    print(f'FACT Task 1 status after acceptance: {status}')
    code, out, err = run([gt, 'task', 'integrate', '--task-id', '1', '--', sys.executable, '-c', 'pass'], root, timeout=300)
    (Path(evidence) / 'integrate.txt').write_text(out + err)
    document = yaml.safe_load(out) if code == 0 else {}
    good = code == 0 and document.get('status') == 'integrated' and document.get('candidate') == submission['candidate']
    rc |= not good
    print(f'{"PASS" if good else "FAIL"} task_integrate: exit {code}; {one_line(out + err, 200)}')
    integration = root / '.graphtraj' / '.agent-worktrees' / 'dev'
    head = git(integration, 'rev-parse', 'HEAD')
    good = is_full_commit_oid(head, object_format='sha256') and repository_object_format(integration) == 'sha256' \
        and run(['git', 'merge-base', '--is-ancestor', submission['candidate'], 'HEAD'], integration)[0] == 0
    rc |= not good
    print(f'{"PASS" if good else "FAIL"} dev holds the candidate at a 64-hex HEAD {head[:16]}…')
    return rc


def main():
    command, *rest = sys.argv[1:]
    if command == 'prepare':
        return prepare(*rest)
    if command == 'layout':
        return layout(*rest)
    if command == 'gate':
        return gate(*rest)
    if command == 'register-ready':
        project, gt, rounds = rest
        code, text = register(project, gt, task_document('1', [], {}, rounds=int(rounds), title='710 worker probe'), ready=True)
        print(f'register and ready Task 1: exit {code}; {one_line(text, 160)}')
        return code
    if command == 'swarm':
        return swarm(*rest)
    if command == 'worker':
        project, timeout, evidence, fmt = rest
        return worker(project, int(timeout), evidence, fmt)
    if command == 'message':
        project, sub, feature, alias, text, evidence, marker, timeout = rest
        return message(project, sub, feature, alias, text, evidence, marker, int(timeout))
    if command == 'budget':
        return budget(*rest)
    if command == 'integrate':
        return integrate(*rest)
    raise SystemExit(f'unknown command {command}')


if __name__ == '__main__':
    sys.exit(main())
