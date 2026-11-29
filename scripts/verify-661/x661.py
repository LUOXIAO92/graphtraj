"""Task 661 step helpers: the isolated project, its state copy, and judgement from Claude Code's native transcript.

Run with an interpreter as named in steps.zsh (needs PyYAML). Sub-commands:
    parents <project>                          ancestors holding .mcp.json, CLAUDE.md, CLAUDE.local.md, AGENTS.md or .claude
    init <stream.jsonl>                        a claude -p stream's init model, login source and answer
    copy-state <source state> <target state>   LOCAL COPY of the Task state (task.yml + definitions per Task, the
                                               Worldline); no realhost/traces/teams/integration, no task-index.json
    mcp <project> <graphtraj-mcp>              project .mcp.json for the candidate; tasks tool pre-approved
    expect <state>                             the current view expected from the copy, computed independently
    wait <claude home> <project> <mark> <C|F> <seconds>   wait for the task_graph call, its result and the answer
    judge <C|F> <claude home> <project> <mark> <out dir>  FACT and CHECK lines; last line RESULT
Nothing here calls a model.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import sys
import time

import yaml

ARGUMENTS = {'C': {'view': 'current', 'details': ['660']}, 'F': {'view': 'full'}}
COARSE = {'task_id', 'title', 'status', 'outcome'}
OVER_LIMIT = re.compile(r'(?i)persisted-output|output too large|exceeds maximum|tool-results/|saved to|'
                        r'maximum allowed tokens')
SAVED = re.compile(r'(/[^\s"\'<>]*tool-results/[^\s"\'<>]+)')
HOME = str(Path.home())


def records(path: Path) -> list[dict]:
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


def tilde(text: str) -> str:
    return text.replace(HOME, '~')


# ------------------------------------------------------------------ preflight and setup

def parents(project: Path) -> int:
    names = ('.mcp.json', 'CLAUDE.md', 'CLAUDE.local.md', 'AGENTS.md', '.claude')
    found = [str(directory / name) for directory in Path(project).resolve().parents for name in names
             if (directory / name).exists()]
    for item in found:
        print('ancestor file:', item)
    print(f'ancestors of {Path(project).resolve()}: {"NONE hold" if not found else "HOLD"} {", ".join(names)}')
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


def copy_state(source: Path, target: Path) -> int:
    """Copy each Task's task.yml and definitions/ and the Worldline; count Tasks on both sides."""
    tasks = [d for d in sorted((source / 'tasks').iterdir()) if (d / 'task.yml').is_file()]
    if target.exists():
        print(f'STOP: {target} exists')
        return 1
    for directory in tasks:
        into = target / 'tasks' / directory.name
        into.mkdir(parents=True)
        shutil.copy2(directory / 'task.yml', into / 'task.yml')
        if (directory / 'definitions').is_dir():
            shutil.copytree(directory / 'definitions', into / 'definitions')
    shutil.copytree(source / 'worldline', target / 'worldline', ignore=shutil.ignore_patterns('.lock'))
    copied = len(list(target.glob('tasks/*/task.yml')))
    shards = len(list((target / 'worldline').glob('*.jsonl')))
    print(f'Harness Task count at copy time: {len(tasks)} | copied Tasks: {copied} | Worldline shards: {shards} | '
          f'no task-index.json: {not (target / "task-index.json").exists()}')
    return 0 if copied == len(tasks) and copied > 0 else 1


def mcp(project: Path, server: str) -> int:
    (project / '.mcp.json').write_text(json.dumps({'mcpServers': {'graphtraj': {'command': server, 'args': []}}},
                                                  indent=2) + '\n')
    settings = project / '.claude' / 'settings.local.json'
    settings.parent.mkdir(exist_ok=True)
    document = json.loads(settings.read_text()) if settings.exists() else {}
    permissions = document.setdefault('permissions', {})
    permissions['allow'] = sorted({*permissions.get('allow', []), 'mcp__graphtraj__tasks'})
    document['enabledMcpjsonServers'] = sorted({*document.get('enabledMcpjsonServers', []), 'graphtraj'})
    settings.write_text(json.dumps(document, indent=2) + '\n')
    print(f'.mcp.json: graphtraj -> {tilde(server)} | permissions.allow {permissions["allow"]} | '
          f'enabledMcpjsonServers {document["enabledMcpjsonServers"]}')
    return 0


# ------------------------------------------------------------------ the expectation, from the copy's own files

def copy_records(state: Path) -> dict[str, dict]:
    """task.yml merged with the task: block of its current definition, read without GraphTraj."""
    found = {}
    for path in (state / 'tasks').glob('*/task.yml'):
        record = yaml.safe_load(path.read_text(encoding='utf-8'))
        text = (path.parent / record['current_definition']).read_text(encoding='utf-8')
        head = text.split('\n---\n', 1)[0].removeprefix('---\n')
        found[str(record['task_id'])] = {**yaml.safe_load(head)['task'], 'status': record['status']}
    return found


def outcome(record: dict) -> str:
    if record['disposition'] != 'active':
        return record['disposition']
    return 'completed' if record['status'] == 'integrated' else record['status']


def expectation(state: Path) -> dict:
    """Task 661's rule for Main (no scope): open work, necessary inputs, summaries; finished roots coarse or counted."""
    tasks = copy_records(state)

    def open_(key: str) -> bool:
        return tasks[key]['disposition'] == 'active' and tasks[key]['status'] != 'integrated'

    shown = {key for key in tasks if open_(key)}
    pending = list(shown)
    while pending:
        key = pending.pop()
        for other in [*tasks[key]['dependencies'], *tasks[key]['replaced_by']]:
            if other not in shown:
                shown.add(other)
                if open_(other) or tasks[other]['replaced_by']:
                    pending.append(other)
    for key in list(shown):
        parent = tasks[key]['parent_id']
        while parent is not None and parent not in shown:
            shown.add(parent)
            parent = tasks[parent]['parent_id']
    roots = {key for key, task in tasks.items() if task['parent_id'] is None}
    coarse = {key for key in shown & roots if not open_(key)}
    listed = shown | {key for key in roots if open_(key)}
    history: dict[str, int] = {}
    for key in roots - listed:
        history[outcome(tasks[key])] = history.get(outcome(tasks[key]), 0) + 1
    return {'tasks': tasks, 'listed': listed, 'coarse': coarse, 'open': {k for k in tasks if open_(k)},
            'history': history}


def expect(state: Path) -> int:
    e = expectation(state)
    print(f'copy: {len(e["tasks"])} Tasks | open {sorted(e["open"], key=int)} | listed {sorted(e["listed"], key=int)} '
          f'| coarse {sorted(e["coarse"], key=int)} | history {sum(e["history"].values())} {e["history"]}')
    return 0


# ------------------------------------------------------------------ Claude Code's native transcript

def transcripts(home: Path, project: Path, after: float) -> list[Path]:
    """Native transcripts of sessions in this project, written after the mark."""
    slug = re.sub(r'[^A-Za-z0-9]', '-', str(project.resolve()))
    names = {slug, slug.replace('-private-tmp-', '-tmp-', 1)}
    found = []
    for name in names:
        found += [p for p in (home / 'projects' / name).glob('*.jsonl') if p.stat().st_mtime > after]
    return sorted(found, key=lambda p: p.stat().st_mtime)


def blocks(record: dict) -> list[dict]:
    content = (record.get('message') or {}).get('content')
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def moment(record: dict) -> float | None:
    """A record's own timestamp (Claude Code writes ISO 8601 with Z) as epoch seconds, or None."""
    from datetime import datetime

    try:
        return datetime.fromisoformat(str(record.get('timestamp')).replace('Z', '+00:00')).timestamp()
    except ValueError:
        return None


def calls(home: Path, project: Path, after: float, step: str) -> tuple[list[dict], list[str], dict[str, int]]:
    """Task_graph calls made by the Main after the mark, with their results and later answers.

    A call is a tool_use block in a main-chain record of type 'assistant' (not isSidechain); its result is the
    tool_result block with that id in a record of type 'user'. Claude Code also writes other record types that
    repeat the tool_use (api-request-blob, the next API request; last-prompt, ...), without a timestamp: they are
    never calls, only counted in the third value, by type. One session's transcript holds C's call and later F's,
    so an assistant tool_use counts only by its own record's timestamp (after the mark); an assistant tool_use
    without a parseable timestamp is returned in the second list (named, never silently counted).
    """
    found, untimed, others = [], [], {}
    for path in transcripts(home, project, after):
        items = records(path)
        uses = {}
        for index, record in enumerate(items):
            kind = record.get('type')
            if kind != 'assistant' or record.get('isSidechain'):
                if kind != 'user' and 'task_graph' in json.dumps(record):
                    label = 'assistant (sidechain)' if kind == 'assistant' else str(kind)
                    others[label] = others.get(label, 0) + 1
                if kind == 'user':
                    for block in blocks(record):
                        if block.get('type') == 'tool_result' and block.get('tool_use_id') in uses:
                            uses[block['tool_use_id']].update(result=block, record=record, result_index=index)
                continue
            for block in blocks(record):
                if block.get('type') == 'tool_use' and str(block.get('name', '')).endswith('__tasks') \
                        and (block.get('input') or {}).get('feature') == 'task_graph':
                    stamp = moment(record)
                    if stamp is None:
                        untimed.append(f'{tilde(str(path))} record {index} (assistant) tool_use {block.get("id")} '
                                       f'timestamp {record.get("timestamp")!r}')
                    elif stamp > after:
                        uses[block.get('id')] = {'path': path, 'use': block, 'index': index, 'at': stamp,
                                                 'result': None, 'record': None, 'answer': None}
        for call in uses.values():
            if call['result'] is not None:
                later = []
                for r in items[call['result_index'] + 1:]:
                    if r.get('type') == 'user' and user_line(r):
                        break  # the USER's next line: a later step's turn
                    if r.get('type') == 'assistant' and not r.get('isSidechain'):
                        later += [b.get('text') for b in blocks(r) if b.get('type') == 'text' and b.get('text')]
                call['answer'] = later[-1] if later else None
            found.append(call)
    return sorted(found, key=lambda call: call['at']), untimed, others


def user_line(record: dict) -> bool:
    """A user record that is a typed line, not a tool result."""
    content = (record.get('message') or {}).get('content')
    if isinstance(content, str):
        return True
    return isinstance(content, list) and bool(content) and not any(
        isinstance(b, dict) and b.get('type') == 'tool_result' for b in content)


def text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return '\n'.join(part.get('text', '') for part in content if isinstance(part, dict))
    return ''


def graph_in(value):
    """The task_graph document inside a parsed result (JSON or YAML text, content blocks or an envelope)."""
    if isinstance(value, str):
        for load in (json.loads, yaml.safe_load):
            try:
                parsed = load(value)
            except Exception:
                continue
            if not isinstance(parsed, str):
                found = graph_in(parsed)
                if found is not None:
                    return found
        return None
    if isinstance(value, dict):
        if isinstance(value.get('tasks'), list) and value.get('view') in ('current', 'full'):
            return value
        for item in value.values():
            found = graph_in(item)
            if found is not None:
                return found
    if isinstance(value, list):
        for item in value:
            found = graph_in(item.get('text') if isinstance(item, dict) and 'text' in item else item)
            if found is not None:
                return found
    return None


def wait(home: Path, project: Path, mark: Path, step: str, seconds: float) -> int:
    after = float(mark.read_text())
    deadline = time.time() + seconds
    seen = None
    while time.time() < deadline:
        timed, untimed, _ = calls(home, project, after, step)  # other record types never end the wait
        if untimed:
            print(f'{time.strftime("%H:%M:%S")} an assistant task_graph tool_use record has no parseable timestamp; '
                  f'judging now: {untimed}')
            return 0
        done = [c for c in timed if c['result'] is not None]
        if done and done[-1]['answer'] is not None:
            print(f'{time.strftime("%H:%M:%S")} the task_graph result and Main\'s answer are in the transcript')
            return 0
        if done and seen is None:
            seen = time.time()
            print(f'{time.strftime("%H:%M:%S")} task_graph result recorded; waiting up to 120 s for the answer')
        if seen is not None and time.time() - seen > 120:
            print(f'{time.strftime("%H:%M:%S")} no answer after the result within 120 s; judging what is recorded')
            return 0
        time.sleep(3)
    print(f'{time.strftime("%H:%M:%S")} TIMEOUT after {seconds:.0f} s: no task_graph result in a transcript under '
          f'{tilde(str(home))}/projects for {project}')
    return 1


def judge(step: str, home: Path, project: Path, mark: Path, out: Path) -> int:
    after = float(mark.read_text())
    out.mkdir(parents=True, exist_ok=True)
    checks: list[tuple[str, bool]] = []
    found, untimed, others = calls(home, project, after, step)
    print(f'FACT transcripts modified after the mark: {[tilde(str(p)) for p in transcripts(home, project, after)]}')
    print(f'FACT assistant task_graph tool_use records timed after the mark '
          f'({time.strftime("%H:%M:%S", time.localtime(after))}): '
          f'{len(found)} at {[time.strftime("%H:%M:%S", time.localtime(c["at"])) for c in found]}')
    print(f'FACT other records mentioning task_graph in these files (any time; never calls; information only): '
          f'{sum(others.values())} {others}')
    for item in untimed:
        print(f'FACT assistant task_graph tool_use WITHOUT a parseable timestamp (not counted): {item}')
    checks.append(('every assistant task_graph tool_use record in these transcripts has a parseable timestamp',
                   not untimed))
    checks.append(('exactly one task_graph call timed after the mark', len(found) == 1))
    if not found:
        return verdict(step, checks)
    call = found[-1]
    use = call['use']
    arguments = (use.get('input') or {}).get('arguments')
    print(f'FACT tool_use {use.get("name")} input {json.dumps(use.get("input"), ensure_ascii=False)}')
    checks.append((f'arguments inline and exactly {json.dumps(ARGUMENTS[step])}', arguments == ARGUMENTS[step]))
    result = call['result'] or {}
    text = text_of(result.get('content'))
    over = bool(OVER_LIMIT.search(text)) and graph_in(text) is None
    saved = SAVED.findall(text)
    print(f'FACT tool_result: {len(text.encode())} bytes as Claude Code recorded it | is_error '
          f'{bool(result.get("is_error"))} | over-limit notice: {over} | saved file named: '
          f'{[tilde(s) for s in saved] or "none"}')
    document = graph_in(text)
    source = 'tool_result inline'
    if document is None and saved and Path(saved[0]).is_file():
        document = graph_in(Path(saved[0]).read_text(encoding='utf-8', errors='replace'))
        source = f'the file Claude Code saved ({tilde(saved[0])})'
    if document is None:
        document = graph_in((call['record'] or {}).get('toolUseResult'))
        source = 'the record\'s toolUseResult' if document is not None else source
    checks.append(('the result is not an error and holds a task_graph document',
                   not result.get('is_error') and document is not None))
    print(f'FACT document read from: {source if document is not None else "nowhere (no document)"}')
    print(f'FACT Main\'s answer: {tilde(str(call["answer"]))[:200]}')
    if document is None:
        (out / f'{step}-result-head.txt').write_text(tilde(text[:4000]))
        return verdict(step, checks)
    size = len(json.dumps(document, ensure_ascii=False).encode())
    print(f'FACT returned document: {size} bytes as compact JSON | {len(document["tasks"])} tasks | view '
          f'{document.get("view")} | scope {document.get("scope")}')
    e = expectation(project / '.graphtraj' / 'state')
    ids = {t['task_id'] for t in document['tasks']}
    if step == 'C':
        checks.append(('Claude Code displayed the result inline (not saved to a file)', not over and not saved))
        coarse = {t['task_id'] for t in document['tasks'] if set(t) == COARSE}
        checks.append((f'task ids equal the expectation from the copy: {len(e["listed"])} '
                       f'(open {len(e["open"])}, necessary inputs and summaries, coarse finished roots '
                       f'{sorted(e["coarse"], key=int)})', ids == e['listed']))
        if ids != e['listed']:
            print(f'FACT missing {sorted(e["listed"] - ids, key=int)} | unexpected {sorted(ids - e["listed"], key=int)}')
        checks.append(('coarse nodes are exactly the finished top-level Tasks the work reaches, with only '
                       'task_id, title, status, outcome', coarse == e['coarse']))
        tasks = e['tasks']
        checks.append(('each coarse node carries the copy\'s title and status and its outcome (retired not completed)',
                       all(t['title'] == tasks[t['task_id']]['title'] and t['status'] == tasks[t['task_id']]['status']
                           and t['outcome'] == outcome(tasks[t['task_id']]) for t in document['tasks']
                           if t['task_id'] in coarse)))
        checks.append(('no delivery, evidence_refs or progress on a coarse node', not any(
            {'delivery', 'evidence_refs', 'progress'} & set(t) for t in document['tasks'] if t['task_id'] in coarse)))
        checks.append(('every other listed Task is a full entry (delivery, progress, folded, outcome)', all(
            {'delivery', 'progress', 'folded', 'outcome'} <= set(t) for t in document['tasks']
            if t['task_id'] not in coarse)))
        history = document.get('history') or {}
        print(f'FACT history: {json.dumps(history, ensure_ascii=False)} | expected '
              f'{sum(e["history"].values())} {e["history"]}')
        checks.append(('one history item: count and per-outcome counts match the copy',
                       history.get('tasks') == sum(e['history'].values()) and history.get('outcomes') == e['history']
                       and 'view full' in str(history.get('hint'))))
        checks.append(('details of 660 present', (document.get('details') or {}).get('660', {}).get('task_id') == '660'))
        (out / 'C-document.json').write_text(json.dumps(document, ensure_ascii=False, indent=1) + '\n')
    else:
        checks.append((f'view full holds every Task of the copy ({len(e["tasks"])})', ids == set(e['tasks'])))
        checks.append(('every entry is a full entry and there is no history item', all(
            'delivery' in t for t in document['tasks']) and 'history' not in document))
        (out / 'F-task-ids.txt').write_text('\n'.join(sorted(ids, key=int)) + '\n')
    return verdict(step, checks)


def verdict(step: str, checks: list[tuple[str, bool]]) -> int:
    for text, ok in checks:
        print(f'CHECK {step}: {"PASS" if ok else "FAIL"} {text}')
    ok = all(ok for _, ok in checks)
    print(f'RESULT {step} {"PASS" if ok else "FAIL"}')
    return 0 if ok else 1


def main(argv: list[str]) -> int:
    command = argv[0] if argv else ''
    if command == 'parents':
        return parents(Path(argv[1]))
    if command == 'init':
        return init(Path(argv[1]))
    if command == 'copy-state':
        return copy_state(Path(argv[1]), Path(argv[2]))
    if command == 'mcp':
        return mcp(Path(argv[1]), argv[2])
    if command == 'expect':
        return expect(Path(argv[1]))
    if command == 'mark':
        Path(argv[1]).write_text(str(time.time()))
        return 0
    if command == 'wait':
        return wait(Path(argv[1]), Path(argv[2]), Path(argv[3]), argv[4], float(argv[5]))
    if command == 'judge':
        return judge(argv[1], Path(argv[2]), Path(argv[3]), Path(argv[4]), Path(argv[5]))
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
