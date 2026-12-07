"""Task 697 read-only diagnosis of one host run (python -I diag697.py <host> <evidence dir> <harness> <values file> <root>...).

For each <root> (a project's .graphtraj or a copy of it): every Main binding's keys and pause, and its checks/* tree
with every file's name, size and age plus, for YAML/JSON records, their keys and any status/outcome/error/reason
field. From <evidence>: the driver timeline (phases, Pi events) and every non-delta record of the host's own output
(screen.log): extension UI requests (notify text, dialogs), failed responses, error/retry events. The stderr.log tail.
Everything is scrubbed: Harness and home paths, the run-time argument words of the values file, key-like strings.
Nothing is changed.
"""
import json
import os
import re
import sys
import time
from pathlib import Path

import yaml

host, evidence, harness, values = sys.argv[1], Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4])
roots = [Path(p) for p in sys.argv[5:]]
secrets = set()
if values.is_file():
    for line in values.read_text().splitlines():
        name, _, value = line.partition('=')
        if name.endswith('_ARGS'):
            secrets |= {w.strip('\'"') for w in value.split() if len(w.strip('\'"')) >= 3 and not w.startswith('-')}
KEYLIKE = re.compile(r'(sk-[A-Za-z0-9_-]{8,}|[A-Za-z0-9_-]{32,})')


def scrub(text):
    text = str(text)
    for old, new in sorted([(harness, '<Harness>'), (os.path.expanduser('~'), '<HOME>')], key=lambda p: -len(p[0])):
        text = text.replace(old, new)
    text = re.sub(r'/Users/[^/\s"]+', '<HOME>', text)
    for word in sorted(secrets, key=len, reverse=True):
        text = text.replace(word, '<value>')
    return KEYLIKE.sub('<redacted>', text)


def show(prefix, text, limit=600):
    text = scrub(text).replace('\n', ' | ')
    print(f'{prefix}{text[:limit]}{" ..." if len(text) > limit else ""}')


now = time.time()
for root in roots:
    print(f'\n## records under {scrub(root)}')
    if not root.exists():
        print('  absent')
        continue
    for binding in sorted(root.glob('**/main-sessions/finalize_*/session.yml')):
        try:
            document = yaml.safe_load(binding.read_text()) or {}
        except (OSError, yaml.YAMLError) as error:
            document = {'unreadable': type(error).__name__}
        print(f'  binding {binding.parent.name}: runtime {document.get("runtime")}, keys {sorted(document)}, user_pause {document.get("user_pause")}')
        for path in sorted(binding.parent.rglob('*')):
            if path.is_dir():
                continue
            rel = path.relative_to(binding.parent)
            print(f'    {rel}  {path.stat().st_size} B  modified {now - path.stat().st_mtime:.0f}s ago')
            if path.suffix in ('.yml', '.yaml', '.json') and path.stat().st_size < 2_000_000:
                try:
                    record = yaml.safe_load(path.read_text())
                except Exception as error:  # noqa: BLE001
                    record = {'unreadable': type(error).__name__}
                if isinstance(record, dict):
                    print(f'      keys {sorted(record)}')
                    for key in ('status', 'outcome', 'error', 'reason', 'decided_before_fork', 'model_source'):
                        if key in record:
                            show(f'      {key}: ', record[key])
                    if 'output' in record:
                        show('      output: ', record['output'], 300)
            elif path.suffix == '.jsonl':
                for line in path.read_text(errors='replace').splitlines()[-8:]:
                    show('      | ', line, 300)

timeline = evidence / 'timeline.json'
if timeline.is_file():
    t = json.loads(timeline.read_text())
    start = t['start']
    print(f'\n## driver timeline: outcome {t.get("outcome")} {scrub(t.get("reason") or "")}')
    for p in t['phases']:
        show(f'  {p["at"] - start:7.1f}s ', ' '.join(f'{k}={v}' for k, v in p.items() if k != 'at'))
    for kind, at in t.get('pi_events', []):
        print(f'  {at - start:7.1f}s pi event {kind}')

screen = evidence / 'screen.log'
print(f'\n## host output records ({scrub(screen)})')
counts = {}
if screen.is_file():
    for line in screen.read_bytes().decode('utf-8', 'replace').splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            if line.strip():
                show('  text: ', line, 300)
            continue
        kind = str(record.get('type'))
        counts[kind] = counts.get(kind, 0) + 1
        if kind == 'extension_ui_request':
            show(f'  ui {record.get("method")}: ', {k: v for k, v in record.items() if k not in ('type',)}, 800)
        elif kind == 'response' and not record.get('success', True):
            show('  failed response: ', record, 600)
        elif re.search(r'error|retry|fail|abort', kind, re.I):
            show(f'  {kind}: ', record, 600)
        elif kind == 'message_end' and isinstance(record.get('message'), dict) and record['message'].get('customType'):
            show('  custom message: ', record['message'].get('customType'), 200)
print(f'  record counts: {counts}')

stderr = evidence / 'stderr.log'
print('\n## stderr tail')
if stderr.is_file():
    for line in stderr.read_text(errors='replace').splitlines()[-40:]:
        show('  ', line, 400)
else:
    print('  absent')
