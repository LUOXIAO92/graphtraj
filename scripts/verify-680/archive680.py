"""Task 680 privacy-safe archive of the real evidence (python -I archive680.py <evidence/live> <archive> <Harness>).

Writes scrubbed copies of the outputs that prove the acceptance criteria into the git-ignored <archive>:
judge-all.txt, judge-child.txt, judge-cross.txt, replay.json (with the paused facts), child.json, and
starts-digest.json, a digest of agy/starts.jsonl (start kind, checker flag, counts; no environment values). The raw
ACP logs are never copied.

Scrub rules: the Harness path becomes <Harness>, $HOME and any /Users/<name> become <HOME>, macOS temporary folders
become <TMPDIR>, e-mail-like accounts become <account>, and the local user name is removed. Every model id seen in a
real agy model list (session/new or a config update, and every session/set_model, in any acp-*.jsonl under the
evidence) becomes <model>, every model display name becomes <model-name>, and the N4 FACT keeps only thinking-level
suffixes. Conversation and session UUIDs stay. It prints only counts, never a token.
"""
import json
import os
import re
import sys
from pathlib import Path

LEVELS = ('minimal', 'low', 'medium', 'high', 'xhigh')
FILES = ('judge-all.txt', 'judge-child.txt', 'judge-cross.txt', 'replay.json', 'child.json')


def model_tokens(evidence: Path) -> tuple[set, set]:
    """Every model id and display name the real agy reported or was asked for, in any ACP log."""
    ids, names = set(), set()
    for path in evidence.rglob('acp-*.jsonl'):
        for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
            try:
                message = json.loads(line).get('msg') or {}
            except (ValueError, AttributeError):
                continue
            result = message.get('result') if isinstance(message.get('result'), dict) else {}
            params = message.get('params') if isinstance(message.get('params'), dict) else {}
            models = result.get('models') or {}
            for model in models.get('availableModels') or []:
                ids.add(model.get('modelId'))
                names.add(model.get('name'))
            ids.add(models.get('currentModelId'))
            if message.get('method') == 'session/set_model':
                ids.add(params.get('modelId'))
            options = (result.get('configOptions') or []) + ((params.get('update') or {}).get('configOptions') or [])
            for option in options:
                if 'model' in str(option.get('id', '')):
                    for choice in option.get('options') or []:
                        if isinstance(choice, dict):
                            ids.add(choice.get('value'))
                            names.add(choice.get('name'))
    return {i for i in ids if isinstance(i, str) and i}, {n for n in names if isinstance(n, str) and n}


def scrubber(harness: str, ids: set, names: set):
    home, user = os.path.expanduser('~'), os.environ.get('USER', '')
    pairs = [(harness, '<Harness>'), ('/private' + harness, '<Harness>'), (home, '<HOME>')]
    pairs += [(token, '<model>') for token in sorted(ids, key=len, reverse=True)]
    pairs += [(token, '<model-name>') for token in sorted(names, key=len, reverse=True)]

    def scrub(text: str) -> str:
        for old, new in pairs:
            text = text.replace(old, new)
        text = re.sub(r'/Users/[^/\s"\']+', '<HOME>', text)
        text = re.sub(r'(/private)?/var/folders/[^\s"\']+?/T(?=/)', '<TMPDIR>', text)
        text = re.sub(r'[\w.+-]+@[\w-]+(\.[\w-]+)+', '<account>', text)
        if user:
            text = re.sub(rf'\b{re.escape(user)}\b', '<user>', text)
        # N4: only the thinking-level suffixes, never family names
        text = re.sub(r'^(FACT 680 N4 [^:]*: ).*$', lambda m: m.group(1) + n4(m.group(0)), text, flags=re.MULTILINE)
        return text
    return scrub


def n4(line: str) -> str:
    found = sorted({level for level in LEVELS if re.search(rf"'{level}'", line)}, key=LEVELS.index)
    return f'thinking-level suffixes present: {found}'


def digest(evidence: Path) -> dict:
    rows = [json.loads(line) for line in (evidence / 'agy' / 'starts.jsonl').read_text().splitlines() if line.strip()]
    starts = [row for row in rows if 'argv' in row]
    kinds = []
    for row in starts:
        argv = row['argv']
        kind = 'checker acp' if row.get('checker') else ('acp' if argv[:1] == ['acp'] else
                                                         ('interactive' if not argv else f'cli {argv[0]}'))
        kinds.append({'at': row['at'], 'pid': row['pid'], 'kind': kind, 'flags': [a for a in argv if a.startswith('-')],
                      'antigravity_env_names': sum(1 for n in row['env_names'] if n.startswith('ANTIGRAVITY_'))})
    exits = {row['pid']: row.get('exit') for row in rows if 'exit' in row}
    for item in kinds:
        item['exit'] = exits.get(item['pid'])
    count = lambda kind: sum(1 for item in kinds if item['kind'] == kind)
    return {'starts': len(kinds), 'checker_acp': count('checker acp'), 'child_acp': count('acp'),
            'interactive': count('interactive'), 'other': len(kinds) - count('checker acp') - count('acp')
            - count('interactive'), 'rows': kinds}


def main() -> int:
    evidence, archive, harness = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    ids, names = model_tokens(evidence)
    scrub = scrubber(harness, ids, names)
    archive.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        if (evidence / name).is_file():
            (archive / name).write_text(scrub((evidence / name).read_text(encoding='utf-8', errors='replace')))
    (archive / 'starts-digest.json').write_text(scrub(json.dumps(digest(evidence), indent=1)))
    (archive / 'tokens.json').write_text(json.dumps({'note': 'counts only; the tokens stay out of the archive',
                                                     'model_ids': len(ids), 'display_names': len(names)}))
    print(f'archive: {sorted(p.name for p in archive.iterdir())}; scrubbed model ids {len(ids)}, display names '
          f'{len(names)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
