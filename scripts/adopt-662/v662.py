"""Task 662 helpers of steps.zsh. Run with -I. Nothing here calls a model or starts agy.

  subst <old1> <new1> <old2> <new2> <file>...
      Replace both strings in each file in ONE pass (longest first), so a replacement is never rewritten again
      (production's scratch directory lies under the Harness). V uses it to move production's files into a
      scratch project and the product's output back.
  vcompare <prediction dir> <harness>
      Each predicted file (relative path) against the Harness's file: UNCHANGED (same bytes), CHANGED (and whether
      only bytes differ, as JSON), NEW (absent in the Harness). Information; exit 0.
  icompare <prediction dir> <harness>
      After I: each predicted file must equal the Harness's file (JSON files as JSON, others as bytes). Exit 1 if not.
  pause <session.yml>
      One line: user_pause and summary_issue of a Main binding (needs PyYAML: production's python).
  stopobs <binding dir> <epoch> <session> <skips file> <checker names at 00>
      The paused Stop hook's observable since <epoch>: Stop events (stop-events.jsonl received_at), checker
      directories (checks/<child>/), this Session's skipped Stops. Exit 1 unless at least one Stop event, no
      checker directory beyond the names 00 listed, and no skip.
  glfp <site-packages>
      graftling's fingerprint: sha256 of its RECORD and direct_url.json, and of every file of the package
      (no __pycache__).
  judge <x661 dir> <state dir> <epoch> <out dir> <transcript>...
      Mr's task_graph judgement from the Main's own transcript, by 661's rule (x661.py, correction 2): a call is a
      main-chain assistant tool_use of mcp__graphtraj__tasks feature task_graph timed after <epoch>; other record
      types (api-request-blob, last-prompt) are counted, never calls. CHECK lines; last line RESULT.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

# 661's SAVED pattern took trailing punctuation into the path ("... saved to /x/tool-results/a.txt."); it is
# fixed here: the path ends before any trailing . , ; : ) ] } quote.
SAVED = re.compile(r'(/[^\s"\'<>]*tool-results/[^\s"\'<>]*?)[.,;:)\]}]*(?=[\s"\'<>]|$)')
BEFORE_BYTES, BYTES_661 = 155093, 7736


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else 'absent'


def subst(pairs: list[str], files: list[str]) -> int:
    table = {pairs[0]: pairs[1], pairs[2]: pairs[3]}
    pattern = re.compile('|'.join(re.escape(k) for k in sorted(table, key=len, reverse=True)))
    for name in files:
        path = Path(name)
        text = path.read_text(encoding='utf-8')
        new = pattern.sub(lambda m: table[m.group(0)], text)
        if new != text:
            path.write_text(new, encoding='utf-8')
    return 0


def files_of(pred: Path) -> list[str]:
    return sorted(str(p.relative_to(pred)) for p in pred.rglob('*') if p.is_file())


def same_json(a: Path, b: Path) -> bool:
    try:
        return json.loads(a.read_text(encoding='utf-8')) == json.loads(b.read_text(encoding='utf-8'))
    except ValueError:
        return False


def vcompare(pred: str, harness: str) -> int:
    root, h = Path(pred), Path(harness)
    for name in files_of(root):
        mine, theirs = root / name, h / name
        if not theirs.is_file():
            print(f'NEW       {name}')
        elif mine.read_bytes() == theirs.read_bytes():
            print(f'UNCHANGED {name}')
        else:
            print(f'CHANGED   {name}{" (as JSON equal: bytes only)" if name.endswith(".json") and same_json(mine, theirs) else ""}')
    return 0


def icompare(pred: str, harness: str) -> int:
    root, h = Path(pred), Path(harness)
    code = 0
    for name in files_of(root):
        mine, theirs = root / name, h / name
        if not theirs.is_file():
            print(f'MISSING {name}')
            code = 1
            continue
        same_bytes = mine.read_bytes() == theirs.read_bytes()
        same = same_bytes or (name.endswith('.json') and same_json(mine, theirs))
        print(f'{"EQUAL  " if same else "DIFF   "} {name}{"" if same_bytes else " (bytes differ)"}')
        code |= not same
    return code


def pause(path: str) -> int:
    import yaml

    try:
        binding = yaml.safe_load(Path(path).read_text(encoding='utf-8'))
    except OSError as error:
        print(f'user_pause=unreadable summary_issue=unreadable ({error.strerror})')
        return 1
    print(f'user_pause={json.dumps(binding.get("user_pause"), sort_keys=True)} '
          f'summary_issue={json.dumps(binding.get("summary_issue"))}')
    return 0


def stopobs(directory: str, epoch: str, session: str, skips: str, names: str) -> int:
    d, t = Path(directory), float(epoch)
    events = []
    try:
        events = [json.loads(line) for line in (d / 'stop-events.jsonl').read_text().splitlines() if line.strip()]
    except OSError:
        pass
    since = [e for e in events if e.get('received_at', 0) >= t]
    checks = sorted(p.name for p in (d / 'checks').glob('*') if p.is_dir())
    try:
        before = sorted(line for line in Path(names).read_text().splitlines() if line.strip())
    except OSError:
        before = None
    new_checks = sorted(set(checks) - set(before or []))
    # A paused Stop may still record an earlier unrecorded check as ended (main_finalize._recover_stale_checks).
    touched = [p.name for p in (d / 'checks').glob('*') if p.is_dir() and p.stat().st_mtime >= t]
    skipped = 0
    try:
        for line in Path(skips).read_text().splitlines():
            if line.strip():
                item = json.loads(line)
                skipped += item.get('at', 0) >= t and item.get('session') == session
    except OSError:
        pass
    print(f'Stop events since the mark: {len(since)} (of {len(events)}; last at '
          f'{since[-1]["received_at"] if since else "-"}) | checker directories now: {len(checks)} (at 00: '
          f'{"NO LIST" if before is None else len(before)}) | new checker directories: {new_checks or "none"} | '
          f'earlier checker directories modified since the mark (information: a stale check recorded as ended): '
          f'{len(touched)} | skipped Stops of this Session since the mark: {skipped}')
    return 0 if since and before is not None and not new_checks and not skipped else 1


def glfp(site: str) -> int:
    s = Path(site)
    info = sorted(s.glob('graftling-*.dist-info'))
    files = sorted(p for p in (s / 'graftling').rglob('*') if p.is_file() and '__pycache__' not in p.parts)
    tree = hashlib.sha256(''.join(f'{p.relative_to(s)} {sha(p)}\n' for p in files).encode()).hexdigest()
    names = ' '.join(p.name for p in info) or 'none'
    record = sha(info[0] / 'RECORD') if len(info) == 1 else 'n/a'
    direct = sha(info[0] / 'direct_url.json') if len(info) == 1 else 'n/a'
    print(f'graftling dist-info {names} | RECORD {record} | direct_url {direct} | files {len(files)} tree {tree}')
    return 0


def judge(x661: str, state: str, epoch: str, out: str, paths: list[str]) -> int:
    sys.path.insert(0, x661)
    import x661 as x

    after, target = float(epoch), Path(out)
    target.mkdir(parents=True, exist_ok=True)
    found, untimed, others = [], [], {}
    for path in [Path(p) for p in paths]:
        items = x.records(path)
        uses = {}
        for index, record in enumerate(items):
            kind = record.get('type')
            if kind != 'assistant' or record.get('isSidechain'):
                if kind != 'user' and 'task_graph' in json.dumps(record):
                    label = 'assistant (sidechain)' if kind == 'assistant' else str(kind)
                    others[label] = others.get(label, 0) + 1
                if kind == 'user':
                    for block in x.blocks(record):
                        if block.get('type') == 'tool_result' and block.get('tool_use_id') in uses:
                            uses[block['tool_use_id']].update(result=block, record=record)
                continue
            for block in x.blocks(record):
                if block.get('type') == 'tool_use' and str(block.get('name', '')) == 'mcp__graphtraj__tasks' \
                        and (block.get('input') or {}).get('feature') == 'task_graph':
                    stamp = x.moment(record)
                    if stamp is None:
                        untimed.append(f'{x.tilde(str(path))} record {index} tool_use {block.get("id")}')
                    elif stamp > after:
                        uses[block.get('id')] = {'use': block, 'at': stamp, 'result': None, 'record': None}
        found += uses.values()
    found.sort(key=lambda c: c['at'])
    default = [c for c in found if (c['use'].get('input') or {}).get('arguments') == {}]
    checks: list[tuple[str, bool]] = []
    print(f'FACT main-chain assistant task_graph tool_use records timed after the mark: {len(found)}, with default '
          f'arguments {{}}: {len(default)}; their inputs: {[json.dumps(c["use"].get("input")) for c in found]}')
    print(f'FACT other records mentioning task_graph (never calls; information): {sum(others.values())} {others}')
    for item in untimed:
        print(f'FACT assistant task_graph tool_use WITHOUT a parseable timestamp (not counted): {item}')
    checks.append(('every assistant task_graph tool_use record has a parseable timestamp', not untimed))
    checks.append(('exactly one task_graph call with DEFAULT arguments {} (no view) after I', len(default) == 1))
    if not default:
        return verdict(checks)
    call = default[0]
    result = call['result'] or {}
    text = x.text_of(result.get('content'))
    saved = SAVED.findall(text)
    over = bool(x.OVER_LIMIT.search(text)) and x.graph_in(text) is None
    print(f'FACT tool_result: {len(text.encode())} bytes as Claude Code recorded it | is_error '
          f'{bool(result.get("is_error"))} | over-limit notice: {over} | saved file named: '
          f'{[x.tilde(s) for s in saved] or "none"}')
    document, source = x.graph_in(text), 'tool_result inline'
    if document is None and saved and Path(saved[0]).is_file():
        document = x.graph_in(Path(saved[0]).read_text(encoding='utf-8', errors='replace'))
        source = f'the file Claude Code saved ({x.tilde(saved[0])}; read for information only)'
    checks.append(('the result has a tool_result, is not an error and holds a task_graph document',
                   call['result'] is not None and not result.get('is_error') and document is not None))
    checks.append(('Claude Code showed the result inline (no over-limit notice, not saved to a file)',
                   not over and not saved and source == 'tool_result inline'))
    print(f'FACT document read from: {source if document is not None else "nowhere"}')
    if document is None:
        (target / 'Mr-result-head.txt').write_text(x.tilde(text[:4000]))
        return verdict(checks)
    size = len(json.dumps(document, ensure_ascii=False).encode())
    print(f'FACT returned document: {size} bytes as compact JSON (before the adoption: {BEFORE_BYTES:,} bytes, '
          f'660 M-b, saved to a file; 661 C: {BYTES_661:,} bytes inline) | {len(document["tasks"])} tasks | view '
          f'{document.get("view")}')
    checks.append((f'the result ({len(text.encode())} bytes) is smaller than the {BEFORE_BYTES:,} bytes before',
                   len(text.encode()) < BEFORE_BYTES))
    checks.append(('the default view is current', document.get('view') == 'current'))
    e = x.expectation(Path(state))
    ids = {t['task_id'] for t in document['tasks']}
    coarse = {t['task_id'] for t in document['tasks'] if set(t) == x.COARSE}
    tasks = e['tasks']
    print(f'FACT expectation from the production state now: {len(tasks)} Tasks | open {sorted(e["open"], key=int)} | '
          f'listed {sorted(e["listed"], key=int)} | coarse {sorted(e["coarse"], key=int)} | history '
          f'{sum(e["history"].values())} {e["history"]}')
    print(f'FACT returned: listed {sorted(ids, key=int)} | coarse {sorted(coarse, key=int)}')
    checks.append(('Task 662 is listed as open work', '662' in ids and '662' in e['open']))
    checks.append((f'task ids equal 661\'s expectation computed from the state ({len(e["listed"])})',
                   ids == e['listed']))
    if ids != e['listed']:
        print(f'FACT missing {sorted(e["listed"] - ids, key=int)} | unexpected {sorted(ids - e["listed"], key=int)}')
    checks.append(('coarse nodes are exactly the finished top-level Tasks the work reaches, with only task_id, '
                   'title, status, outcome', coarse == e['coarse']))
    checks.append(('each coarse node carries the state\'s title, status and outcome', all(
        t['title'] == tasks[t['task_id']]['title'] and t['status'] == tasks[t['task_id']]['status']
        and t['outcome'] == x.outcome(tasks[t['task_id']]) for t in document['tasks'] if t['task_id'] in coarse)))
    checks.append(('every other listed Task is a full entry (delivery, progress, folded, outcome)', all(
        {'delivery', 'progress', 'folded', 'outcome'} <= set(t) for t in document['tasks'] if t['task_id'] not in coarse)))
    history = document.get('history') or {}
    print(f'FACT history: {json.dumps(history, ensure_ascii=False)}')
    checks.append(('one history item: count and per-outcome counts match the state, hint names view full',
                   history.get('tasks') == sum(e['history'].values()) and history.get('outcomes') == e['history']
                   and 'view full' in str(history.get('hint'))))
    (target / 'Mr-document.json').write_text(json.dumps(document, ensure_ascii=False, indent=1) + '\n')
    return verdict(checks)


def verdict(checks: list[tuple[str, bool]]) -> int:
    for text, ok in checks:
        print(f'CHECK 662 Mr {text}: {"PASS" if ok else "FAIL"}')
    ok = all(ok for _, ok in checks)
    print(f'RESULT 662 Mr task_graph: {"PASS" if ok else "FAIL"}')
    return 0 if ok else 1


def main(argv: list[str]) -> int:
    command = argv[0] if argv else ''
    if command == 'subst':
        return subst(argv[1:5], argv[5:])
    if command == 'vcompare':
        return vcompare(argv[1], argv[2])
    if command == 'icompare':
        return icompare(argv[1], argv[2])
    if command == 'pause':
        return pause(argv[1])
    if command == 'stopobs':
        return stopobs(*argv[1:6])
    if command == 'glfp':
        return glfp(argv[1])
    if command == 'judge':
        return judge(argv[1], argv[2], argv[3], argv[4], argv[5:])
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
