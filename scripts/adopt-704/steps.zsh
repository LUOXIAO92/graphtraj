#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 704 scope 1: upgrade <Harness>/.venv-runtime (RT) to graftling 0.14.1 (built from <Harness>/graftling tag
# v0.14.1) and graphtraj 0.14.1 (built from this Worktree's HEAD), then refresh the Harness's Claude Host material
# with the upgraded `graphtraj claude-host --project <Harness> --write` (Claude Code found automatically, no
# --claude). A complete rollback backup goes to <Harness>/tmp/704/backup (refused if it exists; older tmp/*/backup
# never touched): the venv (diff-verified) and every Claude host file the refresh writes (symlinks kept as symlinks).
# Run one step at a time:  zsh <this file> <00|W|I|V|R|C>
#   00  Main, read only. Dialog: none. TMPDIR outside the Harness, clean Worktree, RT has python/graphtraj/
#       graphtraj-mcp at graphtraj 0.14.0 | graftling 0.14.0, the graftling tag resolves to the expected commit, no
#       backup yet; records the non-Claude host files' hashes, the entry Skill symlink and the older backups' listings.
#   W   Main. Dialog: none. Network: none. Builds both wheels into <Harness>/tmp/704/wheels (SHA256SUMS, COMMIT) and
#       validates them together in a scratch venv under TMPDIR (versions, pip check, packaged entry Skill and manuals
#       equal to the Worktree sources). RT untouched.
#   I   THE USER in a normal Terminal (or Main under the standing exception) with no host using RT. Dialog: none.
#       Backs up RT and the Claude host files, installs both wheels --force-reinstall --no-deps --no-index, pip check,
#       then `graphtraj claude-host --project <Harness> --write`. Prints the R command on any failure after install.
#   V   Main (after I). Dialog: none. Versions, installed manuals and entry Skill equal the wheel, host_context.mjs is
#       the tool.run version and passes node --check, non-Claude host files byte-identical to 00, every non-GraphTraj
#       key of .claude/settings.local.json and .mcp.json kept, doctor and runtimes exit 0, older backups unchanged.
#   R   THE USER (no host using RT). Dialog: none. Restores RT and the Claude host files from the backup (replaced
#       copies kept in backup/after-install-<time>). Run the copy in backup/tools.
#   C   Main, after acceptance. Dialog: none. Removes <Harness>/tmp/704 except backup/, and /tmp/graphtraj-704-*
#       only with scripts/verify-704's mark. The backup stays until the user releases it.
# Rehearsal overrides (Engineer only; Main leaves them unset): ADOPT704_H ADOPT704_RT ADOPT704_SCR ADOPT704_TMP
#   ADOPT704_G (graftling repository) ADOPT704_CLAUDE (adds --claude <path> where no Claude Code can be found)
emulate -L zsh
setopt pipe_fail no_unset extended_glob
THIS=${0:A} SD=${0:A:h} STEP=${1:-}
if [[ -f $SD/HARNESS ]]; then H0=$(<$SD/HARNESS) WT0=$(<$SD/WORKTREE) RT0=$(<$SD/RT) SCR0=${SD:h:h}
else WT0=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel 2>/dev/null); H0=${WT0:h:h:h:h}; RT0=$H0/.venv-runtime; SCR0=; fi
H=${ADOPT704_H:-$H0} WT=$WT0 RT=${ADOPT704_RT:-$RT0}; SCR=${ADOPT704_SCR:-${SCR0:-$H/tmp/704}}
G=${ADOPT704_G:-$H/graftling}
TMPP=${ADOPT704_TMP:-/tmp}
RAW=$SCR/raw BK=$SCR/backup WHEELS=$SCR/wheels
TAG=v0.14.1 TAGCOMMIT=78c5b6922bbf62143e38fbce4006bc34699b22f1 NEW=0.14.1 OLD=0.14.0
# Harness host files of other hosts whose bytes must not change.
HOSTFILES=(.graphtraj/antigravity-host/config.json .agents/plugins/graphtraj/hooks.json .codex/hooks.json .codex/config.toml)
# Claude host files the refresh may write; I adds every path the refresh's own preview names.
CLAUDEFILES=(.graphtraj/claude-host/config.json .mcp.json .claude/settings.local.json
             .claude/skills/graphtraj-claude-host .claude/skills/graphtraj)
ENTRY=.claude/skills/graphtraj HOOK=.claude/skills/graphtraj-claude-host/hooks/host_context.mjs
CLAUDEARG=(); [[ -n ${ADOPT704_CLAUDE:-} ]] && CLAUDEARG=(--claude $ADOPT704_CLAUDE)
path=($HOME/.local/bin /opt/homebrew/bin /usr/local/bin $path)
clean() { env -i HOME=$HOME USER=${USER:-} PATH=${(j.:.)path} TERM=${TERM:-xterm} TMPDIR=${TMPDIR:-/tmp} LANG=${LANG:-en_US.UTF-8} "$@"; }
gg() { clean GIT_TERMINAL_PROMPT=0 git "$@"; }
say() { print -- "\n### $*"; }
next() { print -- "\n==> next (paste as is): $*"; }
san() { sed "s#${H:A}#<Harness>#g; s#$H#<Harness>#g; s#$HOME#<HOME>#g"; }
OK=1
ck() { if [[ $1 == 0 ]]; then print -r -- "CHECK 704 $2: PASS${3:+ ($3)}"; else print -r -- "CHECK 704 $2: FAIL${3:+ ($3)}"; OK=0; fi; }
verdict() {
  if (( OK )); then print -- "\nVERDICT 704 $1: PASS"; next "$2"; return 0; fi
  print -- "\nVERDICT 704 $1: FAIL (see the FAIL and STOP lines)"; next "$3"; return 1
}
settle() { grep -qE ': FAIL|^STOP' $1 && OK=0; grep -q '^END-OF-STEP$' $1 || { print -r -- "STOP: step ended before END-OF-STEP"; OK=0; }; }
versions() { clean $RT/bin/python -I -c 'import importlib.metadata as m; print("graphtraj", m.version("graphtraj"), "| graftling", m.version("graftling"))' 2>&1; }
# Every older rollback backup's files with size and modification time (tmp/704/backup excluded); never written.
older() { local d; for d in $H/tmp/*/backup(N/); do [[ $d == $BK ]] && continue; find $d -type f -exec stat -f '%z %m %N' {} + | sort; done; }
hashes() {
  local f t
  for f in $HOSTFILES; do if [[ -f $H/$f ]]; then print -r -- "$f $(shasum -a 256 $H/$f | cut -d' ' -f1)"; else print -r -- "$f absent"; fi; done
  if [[ -L $H/$ENTRY ]]; then t=$(readlink $H/$ENTRY); print -r -- "$ENTRY symlink -> $t SKILL.md $(shasum -a 256 $H/$ENTRY/SKILL.md 2>/dev/null | cut -d' ' -f1)"
  else print -r -- "$ENTRY $([[ -e $H/$ENTRY ]] && print 'not a symlink' || print absent)"; fi
}
cli_checks() {  # $1 label
  local out r
  out=$(cd $H && clean $RT/bin/graphtraj doctor 2>&1); r=$?
  print -r -- "$out" | head -15 | san | sed 's/^/  doctor: /'; ck $r "$1 graphtraj doctor in <Harness> exits 0"
  out=$(cd $H && clean $RT/bin/graphtraj runtimes 2>&1); r=$?
  print -r -- "$out" | head -40 | san | sed 's/^/  runtimes: /'; ck $r "$1 graphtraj runtimes in <Harness> exits 0"
}
mkdir -p $RAW 2>/dev/null

case $STEP in
00)
  say "00 Main, read only. Dialog: none."
  {
    [[ ${${TMPDIR:-/tmp}:A}/ != ${H:A}/* ]]; ck $? "00 TMPDIR outside the Harness"
    [[ -z $(gg -C $WT status --porcelain) ]]; ck $? "00 Worktree clean"
    v=$(gg -C $WT show HEAD:pyproject.toml | grep -m1 '^version'); [[ $v == *\"$NEW\"* ]]; ck $? "00 HEAD $(gg -C $WT rev-parse --short HEAD) is graphtraj $NEW" "$v"
    v=$(gg -C $G rev-parse "$TAG^{commit}" 2>&1); [[ $v == $TAGCOMMIT ]]; ck $? "00 graftling tag $TAG resolves to ${TAGCOMMIT[1,8]}" "found ${v[1,12]}"
    print -r -- "  older backups (never touched): $(print -r -- $H/tmp/*/backup(N/) | san)"
    older > $RAW/backups-00.txt
    [[ -x $RT/bin/python && -x $RT/bin/graphtraj && -x $RT/bin/graphtraj-mcp ]]; ck $? "00 RT has python, graphtraj, graphtraj-mcp"
    v=$(versions); [[ $v == "graphtraj $OLD | graftling $OLD" ]]; ck $? "00 RT is graphtraj $OLD | graftling $OLD" "$v"
    [[ ! -e $BK ]]; ck $? "00 no backup at <Harness>/tmp/704/backup yet"
    hashes > $RAW/hostfiles-00.txt; print -r -- "  host files recorded:"; san < $RAW/hostfiles-00.txt | sed 's/^/    /'
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $RAW/00.txt
  settle $RAW/00.txt
  verdict 00 "zsh $THIS W" "fix the FAIL lines and rerun: zsh $THIS 00" ;;

W)
  say "W Main. Dialog: none. Network: none. Builds and validates both wheels; RT untouched."
  {
    T=$(gg -C $WT rev-parse HEAD) GT=$(gg -C $G rev-parse "$TAG^{commit}")
    [[ -z $(gg -C $WT status --porcelain) ]]; ck $? "W Worktree clean"
    [[ $GT == $TAGCOMMIT ]]; ck $? "W graftling $TAG = ${GT[1,12]}"
    BUILD=$(clean $RT/bin/python -I -c 'import sys; print(sys._base_executable)'); [[ -x $BUILD ]]; ck $? "W build python resolved"
    WTMP=${${TMPDIR:-/tmp}:A}/adopt-704-W-$$; rm -rf $WTMP; mkdir -p $WTMP/src $WTMP/gsrc; trap "rm -rf '$WTMP'" EXIT
    rm -rf $WHEELS; mkdir -p $WHEELS
    gg -C $WT archive $T | tar -x -C $WTMP/src; ck $? "W git archive graphtraj $T"
    gg -C $G archive $TAG | tar -x -C $WTMP/gsrc; ck $? "W git archive graftling $TAG"
    for s in $WTMP/gsrc $WTMP/src; do
      (cd $WTMP && clean $BUILD -m pip wheel -q --no-deps --no-build-isolation --no-cache-dir --disable-pip-version-check -w $WHEELS $s) 2>&1 | grep -v -i cache
    done
    GW=($WHEELS/graftling-$NEW-py3-none-any.whl(N)) PW=($WHEELS/graphtraj-$NEW-py3-none-any.whl(N))
    (( $#GW == 1 && $#PW == 1 && $(print -l $WHEELS/*.whl | wc -l) == 2 )); ck $? "W wheels ${GW[1]:t} and ${PW[1]:t}"
    (cd $WHEELS && shasum -a 256 *.whl > SHA256SUMS) && print -r -- "graftling $GT"$'\n'"graphtraj $T" > $WHEELS/COMMIT; ck $? "W SHA256SUMS and COMMIT written"
    clean $BUILD -m venv $WTMP/venv
    RS=$(print $RT/lib/python3*/site-packages(N[1])) D=$(clean $WTMP/venv/bin/python -I -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
    for f in $RS/*(N); do case ${f:t} in graphtraj|graphtraj-*|graftling|graftling-*|pip|pip-*|__pycache__) ;; *) cp -Rp $f $D/;; esac; done
    clean $WTMP/venv/bin/python -m pip install -q --no-deps --no-index --disable-pip-version-check $GW[1] $PW[1]; ck $? "W both wheels installed into a scratch venv seeded from RT's other packages"
    v=$(clean $WTMP/venv/bin/python -I - $WTMP/src $NEW <<'EOF'
import importlib.metadata as m, sys, sysconfig, tomllib
from pathlib import Path
src, want = Path(sys.argv[1]), sys.argv[2]
assert (m.version('graphtraj'), m.version('graftling')) == (want, want), (m.version('graphtraj'), m.version('graftling'))
from graftling.claude import claude_executables  # noqa: F401  (0.14.1 API used by runtimes)
from graphtraj.runtimes.claude.host import adoption_material
hook = adoption_material(Path('/project'), Path('/claude'))['/project/.claude/skills/graphtraj-claude-host/hooks/host_context.mjs']
assert "on('tool.run'" in hook, 'written host_context.mjs has no tool.run hook'
prefix = Path(sysconfig.get_paths()['data'])
files = tomllib.loads((src / 'pyproject.toml').read_text())['tool']['setuptools']['data-files']
need = {'share/graphtraj/skills/graphtraj', 'share/graphtraj/manuals/setup-project',
        'share/graphtraj/manuals/task-breakdown', 'share/graphtraj/manuals/task-delivery'}
assert need <= set(files), need - set(files)
count = 0
for destination, sources in files.items():
    for source in sources:
        installed = prefix / destination / Path(source).name
        assert installed.read_bytes() == (src / source).read_bytes(), f'{installed} differs from {source}'
        count += 1
print(f'graphtraj {want} graftling {want}; tool.run hook; {count} packaged entry Skill/manual files equal the Worktree')
EOF
); ck $? "W versions, tool.run hook, packaged entry Skill and manuals" "$v"
    v=$(clean $WTMP/venv/bin/python -m pip check --disable-pip-version-check 2>&1); ck $? "W pip check" "${v[1,100]}"
    clean $WTMP/venv/bin/graphtraj claude-host --help > $WTMP/help.txt 2>&1; ck $? "W graphtraj claude-host --help"
    grep -q -- '--write' $WTMP/help.txt && grep -q -- '--project' $WTMP/help.txt; ck $? "W claude-host takes --project and --write (I runs it without --claude)"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $RAW/W.txt
  settle $RAW/W.txt
  verdict W "zsh $THIS I    (THE USER in a normal Terminal with no host using .venv-runtime; or Main under the standing exception)" "report $RAW/W.txt to the team" ;;

I)
  say "I THE USER (no host using .venv-runtime). Dialog: none."
  rm -f $RAW/I.started
  {
    [[ ! -e $BK ]] || { print -r -- "STOP: <Harness>/tmp/704/backup exists; a backup is never overwritten"; exit 1; }
    [[ -z $(gg -C $WT status --porcelain) ]] || { print -r -- "STOP: Worktree not clean"; exit 1; }
    T=$(gg -C $WT rev-parse HEAD) GT=$(gg -C $G rev-parse "$TAG^{commit}")
    [[ $(<$WHEELS/COMMIT) == "graftling $GT"$'\n'"graphtraj $T" ]] 2>/dev/null || { print -r -- "STOP: wheels/COMMIT does not match HEAD and $TAG; run W"; exit 1; }
    (cd $WHEELS && shasum -a 256 -c SHA256SUMS > /dev/null 2>&1) || { print -r -- "STOP: SHA256SUMS check failed; run W"; exit 1; }
    GW=($WHEELS/graftling-$NEW-py3-none-any.whl(N)) PW=($WHEELS/graphtraj-$NEW-py3-none-any.whl(N))
    (( $#GW == 1 && $#PW == 1 )) || { print -r -- "STOP: expected the two wheels"; exit 1; }
    [[ $(versions) == "graphtraj $OLD | graftling $OLD" ]] || { print -r -- "STOP: RT is not graphtraj $OLD | graftling $OLD: $(versions)"; exit 1; }
    ck 0 "I pre-install checks (backup absent, clean Worktree, wheels = $T / ${GT[1,12]}, SHA256 ok, RT at $OLD)"
    mkdir -p $BK/tools && chmod 700 $BK
    cp -p $THIS $BK/tools/steps.zsh; print -r -- $H > $BK/tools/HARNESS; print -r -- $WT > $BK/tools/WORKTREE; print -r -- $RT > $BK/tools/RT
    print -r -- "before: $(versions)" > $BK/versions.txt
    cp -Rp $RT $BK/venv && diff -rq $RT $BK/venv > /dev/null; ck $? "I RT copied and diff-verified at <Harness>/tmp/704/backup/venv"
    (( OK )) || { print -r -- "STOP: backup failed; RT untouched"; exit 1; }
    touch $BK/COMPLETE $RAW/I.started
    clean $RT/bin/python -m pip install --force-reinstall --no-deps --no-index --disable-pip-version-check --no-cache-dir -q $GW[1] $PW[1]; ck $? "I installed ${GW[1]:t} and ${PW[1]:t} (--force-reinstall --no-deps --no-index)"
    v=$(clean $RT/bin/python -m pip check --disable-pip-version-check 2>&1); ck $? "I pip check" "${v[1,100]}"
    v=$(versions); [[ $v == "graphtraj $NEW | graftling $NEW" ]]; ck $? "I RT is graphtraj $NEW | graftling $NEW" "$v"
    # What the refresh writes: the upgraded CLI's own preview (stdout JSON keys), plus the fixed list.
    (cd $H && clean $RT/bin/graphtraj claude-host --project $H $CLAUDEARG > $RAW/I-preview.json 2> $RAW/I-preview.err); ck $? "I claude-host preview (no --write; Claude Code found automatically)" "$(san < $RAW/I-preview.err | tr '\n' ' ' | cut -c1-160)"
    rel=(${(f)"$(clean $RT/bin/python -I -c 'import json, sys; h = sys.argv[1].rstrip("/") + "/"; print("\n".join(sorted(k[len(h):] for k in json.load(open(sys.argv[2])) if k.startswith(h))))' ${H:A} $RAW/I-preview.json)"})
    print -r -- "  the refresh writes: ${rel[*]}"
    tops=(); for f in $CLAUDEFILES $rel; do [[ $f == .claude/skills/graphtraj-claude-host/* || $f == $ENTRY/* ]] && continue; (( ${tops[(Ie)$f]} )) || tops+=$f; done
    mkdir -p $BK/claude-host-files; : > $BK/claude-host-files/MANIFEST
    for f in $tops; do
      if [[ -e $H/$f || -L $H/$f ]]; then mkdir -p $BK/claude-host-files/${f:h} && cp -RPp $H/$f $BK/claude-host-files/$f && print -r -- "saved $f" >> $BK/claude-host-files/MANIFEST
      else print -r -- "absent $f" >> $BK/claude-host-files/MANIFEST; fi
    done
    bad=0; for f in ${(f)"$(grep '^saved ' $BK/claude-host-files/MANIFEST | cut -c7-)"}; do
      if [[ -L $H/$f ]]; then [[ -L $BK/claude-host-files/$f && $(readlink $H/$f) == $(readlink $BK/claude-host-files/$f) ]] || bad=1
      else diff -rq $H/$f $BK/claude-host-files/$f > /dev/null || bad=1; fi
    done
    (( ! bad )); ck $? "I Claude host files backed up ($(grep -c '^saved ' $BK/claude-host-files/MANIFEST) saved, $(grep -c '^absent ' $BK/claude-host-files/MANIFEST) absent; symlinks kept)"
    (( OK )) || { print -r -- "STOP: Claude host file backup failed; no refresh written"; exit 1; }
    touch $BK/claude-host-files/COMPLETE
    (cd $H && clean $RT/bin/graphtraj claude-host --project $H $CLAUDEARG --write > $RAW/I-write.json 2> $RAW/I-write.err); ck $? "I graphtraj claude-host --project <Harness> --write"
    san < $RAW/I-write.err | sed 's/^/  stderr: /'
    grep -q '\.gitignore' $RAW/I-write.err && grep -q -i restart $RAW/I-write.err; ck $? "I .gitignore and restart reminders on stderr"
    grep -q "Kept .*$ENTRY/SKILL.md" $RAW/I-write.err && print -r -- "  note: the user's own $ENTRY was kept (no .graphtraj-managed marker), as designed"
    cli_checks I
    print -r -- "  installed now: $(versions)"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $RAW/I.txt
  settle $RAW/I.txt
  if (( ! OK )) && [[ -e $RAW/I.started ]]; then verdict I "" "zsh $BK/tools/steps.zsh R    (rollback from the backup)"; exit 1; fi
  verdict I "zsh $THIS V    (Main)" "report $RAW/I.txt to the team (RT unchanged)" ;;

V)
  say "V Main. Dialog: none. Network: none."
  {
    [[ -e $BK/COMPLETE && -e $BK/claude-host-files/COMPLETE ]]; ck $? "V backup complete at <Harness>/tmp/704/backup (venv and Claude host files)"
    v=$(versions); [[ $v == "graphtraj $NEW | graftling $NEW" ]]; ck $? "V RT is graphtraj $NEW | graftling $NEW" "$v"
    PW=($WHEELS/graphtraj-$NEW-py3-none-any.whl(N))
    v=$(clean $RT/bin/python -I - $PW[1] <<'EOF'
import sys, sysconfig, zipfile
from pathlib import Path
prefix = Path(sysconfig.get_paths()['data'])
with zipfile.ZipFile(sys.argv[1]) as wheel:
    members = [n for n in wheel.namelist() if '.data/data/share/graphtraj/' in n and not n.endswith('/')]
    assert any('/skills/graphtraj/SKILL.md' in n for n in members) and any('/manuals/' in n for n in members), members
    for name in members:
        installed = prefix / name.split('.data/data/', 1)[1]
        assert installed.read_bytes() == wheel.read(name), f'{installed} differs from the wheel'
print(f'{len(members)} share/graphtraj files (entry Skill and manuals) equal the wheel')
EOF
); ck $? "V installed share/graphtraj/manuals/** and skills/graphtraj/SKILL.md" "$v"
    grep -q "on('tool.run'" $H/$HOOK; ck $? "V $HOOK has on('tool.run'"
    clean node -e 'const s = require("fs").readFileSync(process.argv[1], "utf8"); const i = s.indexOf("on(\x27tool.check\x27"); const j = s.indexOf("on(\x27tool.run\x27"); process.exit(i >= 0 && j > i && !/prepare/.test(s.slice(i, j)) ? 0 : 1);' $H/$HOOK; ck $? "V tool.check prepares nothing (prepare only in tool.run)"
    clean node --check $H/$HOOK; ck $? "V node --check $HOOK"
    clean $RT/bin/python -I -c 'import json, sys; c = json.load(open(sys.argv[1])); s = json.load(open(sys.argv[2]))["env"]; m = json.load(open(sys.argv[3]))["mcpServers"]["graphtraj"]; assert s["GRAFTLING_CLAUDE_HOST_PYTHON"] == m["command"] == sys.argv[4], (s, m); assert c["claude"], c' \
      $H/.graphtraj/claude-host/config.json $H/.claude/settings.local.json $H/.mcp.json $RT/bin/python 2>&1 | san; ck $? "V settings env and .mcp.json name RT's python; config.json names a Claude Code"
    hashes > $RAW/hostfiles-V.txt
    diff $RAW/hostfiles-00.txt $RAW/hostfiles-V.txt | san; ck $? "V non-Claude host files and the entry Skill symlink unchanged since 00"
    for f in .claude/settings.local.json .mcp.json; do
      v=$(clean $RT/bin/python -I - $BK/claude-host-files/$f $H/$f <<'EOF'
import json, sys
def mentions(value):
    text = json.dumps(value).lower()
    return 'graphtraj' in text or 'graftling' in text
lost, changed = [], []
def walk(before, after, where):
    # A key naming GraphTraj/graftling, a list item or a scalar mentioning it is GraphTraj-owned;
    # other dicts are walked, so the user's entries beside a GraphTraj one are still compared.
    if isinstance(before, dict):
        if not isinstance(after, dict):
            lost.append(where or '/'); return
        for key, value in before.items():
            here = f'{where}/{key}'
            if mentions(key) or (not isinstance(value, (dict, list)) and mentions(value)):
                if after.get(key) != value: changed.append(here)
            elif key not in after: lost.append(here)
            else: walk(value, after[key], here)
    elif isinstance(before, list):
        if not isinstance(after, list): lost.append(where); return
        lost.extend(f'{where}[{i}]' for i, item in enumerate(before) if not mentions(item) and item not in after)
        changed.extend(f'{where}[{i}]' for i, item in enumerate(before) if mentions(item) and item not in after)
    elif before != after:
        lost.append(where)
try:
    before = json.load(open(sys.argv[1]))
except FileNotFoundError:
    print('absent before; nothing to keep'); sys.exit(0)
walk(before, json.load(open(sys.argv[2])), '')
print(f'GraphTraj-owned changed: {changed or "none"}; non-GraphTraj lost or changed: {lost or "none"}')
sys.exit(1 if lost else 0)
EOF
); ck $? "V $f keeps every non-GraphTraj key" "$v"
    done
    cli_checks V
    older > $RAW/backups-V.txt; diff -q $RAW/backups-00.txt $RAW/backups-V.txt > /dev/null; ck $? "V older tmp/*/backup unchanged since 00 ($(wc -l < $RAW/backups-00.txt | tr -d ' ') listed files)"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $RAW/V.txt
  settle $RAW/V.txt
  verdict V "zsh $WT/scripts/verify-704/steps.zsh preflight    (Main; report $RAW/V.txt first. Backup kept; rollback: zsh $BK/tools/steps.zsh R)" "zsh $BK/tools/steps.zsh R    (if rollback is needed; report $RAW/V.txt)" ;;

R)
  say "R THE USER (no host using .venv-runtime). Dialog: none."
  {
    [[ -e $BK/COMPLETE ]] || { print -r -- "STOP: no complete backup"; exit 1; }
    KEEP=$BK/after-install-$(date +%Y%m%dT%H%M%S); mkdir -p $KEEP/claude-host-files
    mv $RT $KEEP/venv && cp -Rp $BK/venv $RT && diff -rq $BK/venv $RT > /dev/null; ck $? "R RT restored from the backup (replaced venv in ${KEEP:t})"
    if [[ -e $BK/claude-host-files/COMPLETE ]]; then
      while read -r kind f; do
        if [[ -e $H/$f || -L $H/$f ]]; then mkdir -p $KEEP/claude-host-files/${f:h} && mv $H/$f $KEEP/claude-host-files/$f; fi
        [[ $kind == saved ]] || continue
        mkdir -p $H/${f:h} && cp -RPp $BK/claude-host-files/$f $H/$f; ck $? "R restored <Harness>/$f"
      done < $BK/claude-host-files/MANIFEST
    else print -r -- "  Claude host files: no complete backup (I stopped before the refresh); none changed"; fi
    print -r -- "  restored: $(versions) | $(<$BK/versions.txt)"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $BK/R.txt
  settle $BK/R.txt
  verdict R "none: rollback complete (restart Claude Code so it loads the restored files)" "report $BK/R.txt" ;;

C)
  say "C Main, after acceptance. Dialog: none. Keeps <Harness>/tmp/704/backup."
  {
    for d in $SCR/*(N) $SCR/.*(N); do [[ ${d:t} == backup ]] && continue; rm -rf $d; ck $? "C removed <Harness>/tmp/704/${d:t}"; done
    for d in $TMPP/graphtraj-704-*(N/); do if [[ -f $d/.made-by-verify-704 ]]; then rm -rf $d; ck $? "C removed $d"; else print -r -- "  $d: no verify-704 mark, left alone"; fi; done
    [[ -e $BK/COMPLETE || ! -e $BK ]]; ck $? "C backup $([[ -e $BK ]] && print kept || print 'absent (adoption not run)')"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee ${TMPDIR:-/tmp}/adopt-704-C.txt
  settle ${TMPDIR:-/tmp}/adopt-704-C.txt
  verdict C "none: cleanup done (backup kept until the user releases it)" "report this output to the team" ;;

*) print -r -- "usage: zsh $THIS 00|W|I|V|R|C"; exit 2 ;;
esac
