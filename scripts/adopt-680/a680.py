"""Task 680 adoption helper for steps.zsh (run with python -I). Reads and edits only the files it is given.
(Task 676's a676.py; 680 excludes the published 0.13.1, which lacks the antigravity child hooks, and adds
``checker``, ``marking-facts`` and ``worldline``.)

  spec <pyproject.toml> <V>          graphtraj's requirement on graftling: exit 0 when it admits V and excludes the
                                     published 0.13.1; else print the one-line change and exit 1
  requires <wheel> <V>               the same test on a built graphtraj wheel's Requires-Dist
  version-of <wheel>                 print the wheel's Version
  record <graftling checkout> <V> <marking> <text>
                                     write the user's recorded section 7 line "- V is <marking><text>" into both
                                     PUBLIC_API.md copies (kept when identical, refused when different) and correct
                                     the stale "Unreleased (674)" label
  release <graftling checkout> <V> <compatible|incompatible>
                                     STOP (writing nothing) unless PUBLIC_API.md section 7 (root and packaged copy)
                                     records "- V is compatible|incompatible"; then set src/graftling/__init__.py's
                                     __version__ and the bundled manifests' "version" (MANIFESTS) to V and turn
                                     CHANGELOG.md's "## Unreleased" heading into "## V (<marking>)" (its "unchanged
                                     until the release" line removed); refuse unless each edit applies exactly once
  wheel-manifests <wheel> <V>        the built graftling wheel's __version__ and bundled manifests all equal V
  exempt <config.yml>                YAML-check the project configuration: when it has no task_graph, APPEND
                                     task_graph.exempt_tasks ["516"] (comments and other keys stay as they are);
                                     when it already names exactly ["516"], change nothing; otherwise exit 2
  compare <prediction dir> <root>    every file under the prediction dir against the same path under root:
                                     EQUAL or DIFFERENT; exit 1 on any difference
  map <from> <to> <file>...          replace every occurrence of the path <from> with <to> in each file
  checker <host config.json> <model> <level>
                                     idempotently set the local lightweight checker override
                                     {"checker": {"model", "reasoning_effort"}} (681's field names); other keys
                                     stay; prints only whether it changed, never the values
  checker-is <host config.json> <model> <level>   exit 0 when the override holds exactly those values
  marking-facts <graftling checkout> <V> <previous tag>
                                     facts for the user's compatible/incompatible decision (decides nothing)
  worldline <MCP answer line>        683: a default worldline_read call answered a bounded slice
"""
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

from pip._vendor.packaging.requirements import Requirement

# The bundled manifests that carry the package version (test_agents_mcp_bridge checks they equal __version__;
# the 0.13.0 tag missed them, Task 676 T), and the PUBLIC_API.md copies whose section 7 records each version.
MANIFESTS = ('src/graftling/dsh/package.json', 'src/graftling/pi/package.json',
             'src/graftling/claude-plugin/.claude-plugin/plugin.json')
API_FILES = ('PUBLIC_API.md', 'src/graftling/PUBLIC_API.md')
# The published version without the antigravity child hooks GraphTraj 679 needs (Task 679 leader, carried item 1).
EXCLUDED = '0.13.1'


def suggested(version: str) -> str:
    major, minor, _ = (int(part) for part in version.split('.'))
    return f'"graftling>={version},<{major}.{minor + 1}",'


def judge_requirement(text: str, version: str) -> int:
    requirement = Requirement(text)
    ok = requirement.specifier.contains(version) and not requirement.specifier.contains(EXCLUDED)
    print(f'graftling requirement {requirement.specifier}: admits {version}: {requirement.specifier.contains(version)}; '
          f'excludes the published {EXCLUDED}: {not requirement.specifier.contains(EXCLUDED)}')
    if not ok:
        print(f'CHANGE NEEDED (pyproject.toml [project] dependencies, one line): {suggested(version)}')
    return 0 if ok else 1


def spec(pyproject: Path, version: str) -> int:
    found = re.findall(r'^\s*"(graftling[^"]*)",?\s*$', pyproject.read_text(encoding='utf-8'), re.MULTILINE)
    if len(found) != 1:
        print(f'expected one graftling requirement line, found {found}')
        return 1
    return judge_requirement(found[0], version)


def metadata(wheel: Path) -> str:
    with zipfile.ZipFile(wheel) as archive:
        [name] = [item for item in archive.namelist() if item.endswith('.dist-info/METADATA')]
        return archive.read(name).decode()


def requires(wheel: Path, version: str) -> int:
    found = [line.split(':', 1)[1].strip() for line in metadata(wheel).splitlines()
             if line.startswith('Requires-Dist:') and line.split(':', 1)[1].strip().startswith('graftling')]
    print(f'{wheel.name} Requires-Dist: {found}')
    return judge_requirement(found[0], version) if len(found) == 1 else 1


def version_of(wheel: Path) -> int:
    print(next(line.split(':', 1)[1].strip() for line in metadata(wheel).splitlines() if line.startswith('Version:')))
    return 0


STALE_LABEL = ('  Unreleased (674): ', '  0.13.0 (674): ')   # text that shipped in 0.13.0 (680 correction 3)


def record(checkout: Path, version: str, marking: str, text: str) -> int:
    """Write the user's recorded section 7 classification of ``version`` into both PUBLIC_API.md copies.

    Adds ``- <version> is <marking>`` + ``text`` at the top of "Recorded classifications" when absent, keeps an
    identical record, refuses a different one; also corrects the stale "Unreleased (674)" label.
    """
    anchor = 'Recorded classifications:\n\n'
    for name in API_FILES:
        path = checkout / name
        body = path.read_text(encoding='utf-8')
        found = re.findall(rf'^- {re.escape(version)} is (compatible|incompatible)\b', body, re.MULTILINE)
        if found and found != [marking]:
            print(f'STOP: {name} already records {version} as {found}; nothing written')
            return 1
        if not found:
            if body.count(anchor) != 1:
                print(f'STOP: {name} has no single "Recorded classifications:" anchor; nothing written')
                return 1
            body = body.replace(anchor, anchor + f'- {version} is {marking}{text}\n', 1)
        body = body.replace(*STALE_LABEL)
        path.write_text(body, encoding='utf-8')
    print(f'PUBLIC_API.md section 7 (both copies) records "- {version} is {marking} ..."; '
          f'"Unreleased (674)" label corrected to "0.13.0 (674)"')
    return 0


def release(checkout: Path, version: str, marking: str) -> int:
    if marking not in ('compatible', 'incompatible'):
        print('marking must be compatible or incompatible')
        return 1
    unclassified = [name for name in API_FILES if (checkout / name).is_file() and not re.search(
        rf'^- {re.escape(version)} is {marking}\b', (checkout / name).read_text(encoding='utf-8'),
        re.MULTILINE)]
    if unclassified or not any((checkout / name).is_file() for name in API_FILES):
        print(f'STOP: PUBLIC_API.md section 7 has no recorded classification line "- {version} is {marking} ..." in '
              f'{unclassified or list(API_FILES)}; nothing written. Add it (and the README / install docs a release '
              f'updates, as the 0.12.0 release commit did) on dev first, then rerun prep.')
        return 1
    init, changelog = checkout / 'src' / 'graftling' / '__init__.py', checkout / 'CHANGELOG.md'
    code, log = init.read_text(encoding='utf-8'), changelog.read_text(encoding='utf-8')
    versions = re.findall(r'^__version__ = "[^"]*"$', code, re.MULTILINE)
    unreleased = re.findall(r'^## Unreleased\n\n(?:The version number is unchanged until the release[^\n]*\n\n)?',
                            log, re.MULTILINE)
    manifests = {name: (checkout / name).read_text(encoding='utf-8') for name in MANIFESTS}
    fields = {name: re.findall(r'^  "version": "[^"]*",?$', text, re.MULTILINE) for name, text in manifests.items()}
    if len(versions) != 1 or len(unreleased) != 1 or f'\n## {version} ' in log \
            or any(len(found) != 1 for found in fields.values()):
        print(f'refused: __version__ lines {len(versions)}, "## Unreleased" headings {len(unreleased)}, '
              f'{version} already in CHANGELOG.md: {f"## {version} " in log}, top-level "version" fields '
              f'{ {name: len(found) for name, found in fields.items()} }')
        return 1
    init.write_text(code.replace(versions[0], f'__version__ = "{version}"'), encoding='utf-8')
    for name, text in manifests.items():
        line = fields[name][0]
        new = re.sub(r'"version": "[^"]*"', f'"version": "{version}"', line)
        (checkout / name).write_text(text.replace(line, new, 1), encoding='utf-8')
        assert json.loads((checkout / name).read_text(encoding='utf-8'))['version'] == version
    changelog.write_text(log.replace(unreleased[0], f'## {version} ({marking})\n\n', 1), encoding='utf-8')
    print(f'__version__ = "{version}"; {", ".join(MANIFESTS)}: "version": "{version}"; CHANGELOG.md: '
          f'"## Unreleased" -> "## {version} ({marking})"')
    return 0


def wheel_manifests(wheel: Path, version: str) -> int:
    """The built graftling wheel's __version__ and its bundled manifests' "version": each must be V."""
    found = {}
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        init = archive.read('graftling/__init__.py').decode()
        found['graftling/__init__.py'] = (re.findall(r'^__version__ = "([^"]*)"$', init, re.MULTILINE) or [None])[0]
        for name in MANIFESTS:
            inside = name.removeprefix('src/')
            found[inside] = json.loads(archive.read(inside))['version'] if inside in names else 'MISSING'
    for name, value in found.items():
        print(f'{"OK       " if value == version else "DIFFERENT"} {name}: {value}')
    return 0 if all(value == version for value in found.values()) else 1


def exempt(config: Path) -> int:
    import yaml

    text = config.read_text(encoding='utf-8') if config.is_file() else ''
    document = yaml.safe_load(text) if text.strip() else {}
    if not isinstance(document, dict):
        print(f'{config}: not a mapping; nothing written')
        return 2
    current = document.get('task_graph')
    if current == {'exempt_tasks': ['516']}:
        print(f'{config}: task_graph.exempt_tasks ["516"] already present; nothing written')
        return 0
    if current is not None:
        print(f'{config}: task_graph is already {current!r}; nothing written (tell Main)')
        return 2
    addition = ('' if not text or text.endswith('\n') else '\n') + 'task_graph:\n  exempt_tasks:\n    - "516"\n'
    config.write_text(text + addition, encoding='utf-8')
    after = yaml.safe_load(config.read_text(encoding='utf-8'))
    ok = after.get('task_graph') == {'exempt_tasks': ['516']} and {k: v for k, v in after.items() if k != 'task_graph'} \
        == {k: v for k, v in document.items()}
    print(f'{config}: appended task_graph.exempt_tasks ["516"]; other keys unchanged: {ok}')
    return 0 if ok else 2


def compare(prediction: Path, root: Path) -> int:
    differ = 0
    predicted = sorted(item for item in prediction.rglob('*') if item.is_file())
    if not predicted:
        print(f'no predicted file under {prediction}: nothing to compare')
        return 1
    for path in predicted:
        name = path.relative_to(prediction)
        target = root / name
        same = target.is_file() and target.read_bytes() == path.read_bytes()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
        print(f'{"EQUAL    " if same else "DIFFERENT"} {name} (predicted sha256 {digest}...)')
        differ += not same
    return 1 if differ else 0


def map_paths(source: str, destination: str, files: list) -> int:
    for name in files:
        path = Path(name)
        path.write_text(path.read_text(encoding='utf-8').replace(source, destination), encoding='utf-8')
    return 0


def checker(config: Path, model: str, level: str) -> int:
    document = json.loads(config.read_text(encoding='utf-8'))
    wanted = {'model': model, 'reasoning_effort': level}
    if document.get('checker') == wanted:
        print(f'{config.name}: the local checker override already holds the given model and level; nothing written')
        return 0
    before = 'replaced' if 'checker' in document else 'added'
    document['checker'] = wanted
    config.write_text(json.dumps(document, indent=2) + '\n', encoding='utf-8')
    print(f'{config.name}: local checker override {before} (model and reasoning_effort from the run-time values)')
    return 0


def checker_is(config: Path, model: str, level: str) -> int:
    held = json.loads(config.read_text(encoding='utf-8')).get('checker')
    return 0 if held == {'model': model, 'reasoning_effort': level} else 1


def marking_facts(checkout: Path, version: str, previous: str) -> int:
    import subprocess

    def show(ref, name):
        done = subprocess.run(['git', '-C', str(checkout), 'show', f'{ref}:{name}'], capture_output=True, text=True)
        return done.stdout

    names = lambda text: set(re.findall(r'`([A-Za-z_][A-Za-z0-9_.]*)`', text))
    old, new = show(previous, 'PUBLIC_API.md'), show('dev', 'PUBLIC_API.md')
    exports = lambda text: set(re.findall(r'"([A-Za-z_][A-Za-z0-9_]*)",', text))
    old_all, new_all = exports(show(previous, 'src/graftling/__init__.py')), exports(show('dev', 'src/graftling/__init__.py'))
    log = show('dev', 'CHANGELOG.md')
    unreleased = log.split('## Unreleased', 1)[1].split('\n## ', 1)[0] if '## Unreleased' in log else ''
    print(f'FACT marking: PUBLIC_API.md names in {previous} but not on dev: {sorted(names(old) - names(new))}; '
          f'new names: {len(names(new) - names(old))}')
    print(f'FACT marking: graftling __all__ removed {sorted(old_all - new_all)}, added {sorted(new_all - old_all)}')
    print(f'FACT marking: CHANGELOG "## Unreleased" sections: {re.findall(r"^### (.+)$", unreleased, re.MULTILINE)}')
    for line in unreleased.splitlines():
        if line.startswith('- `antigravity` is no longer refused'):
            print(f'FACT marking: Changed: {line[2:]} ... (657\'s documented "Antigravity is never a child" refusal is withdrawn)')
    recorded = re.findall(rf'^- {re.escape(version)} is (compatible|incompatible)\b', new, re.MULTILINE)
    print(f'FACT marking: PUBLIC_API.md section 7 records {version}: {recorded or "nothing yet"}')
    return 0


def worldline(line: str) -> int:
    answer = json.loads(line)
    document = (answer.get('result') or {}).get('structuredContent') or {}
    size = len(line.encode('utf-8'))
    ok = ({'total', 'start', 'stop', 'events'} <= set(document) and len(document['events']) <= 20
          and document['stop'] - document['start'] == len(document['events']) and size <= 256 * 1024)
    print(f'worldline_read default: total {document.get("total")}, slice [{document.get("start")}, {document.get("stop")}), '
          f'{len(document.get("events") or [])} events, response {size} bytes (limit 262144)')
    return 0 if ok else 1


if __name__ == '__main__':
    command, rest = sys.argv[1], sys.argv[2:]
    if command == 'spec':
        sys.exit(spec(Path(rest[0]), rest[1]))
    if command == 'requires':
        sys.exit(requires(Path(rest[0]), rest[1]))
    if command == 'version-of':
        sys.exit(version_of(Path(rest[0])))
    if command == 'release':
        sys.exit(release(Path(rest[0]), rest[1], rest[2]))
    if command == 'record':
        sys.exit(record(Path(rest[0]), rest[1], rest[2], rest[3]))
    if command == 'wheel-manifests':
        sys.exit(wheel_manifests(Path(rest[0]), rest[1]))
    if command == 'exempt':
        sys.exit(exempt(Path(rest[0])))
    if command == 'compare':
        sys.exit(compare(Path(rest[0]), Path(rest[1])))
    if command == 'map':
        sys.exit(map_paths(rest[0], rest[1], rest[2:]))
    if command == 'checker':
        sys.exit(checker(Path(rest[0]), rest[1], rest[2]))
    if command == 'checker-is':
        sys.exit(checker_is(Path(rest[0]), rest[1], rest[2]))
    if command == 'marking-facts':
        sys.exit(marking_facts(Path(rest[0]), rest[1], rest[2]))
    if command == 'worldline':
        sys.exit(worldline(rest[0]))
    sys.exit(f'unknown command {command}')
