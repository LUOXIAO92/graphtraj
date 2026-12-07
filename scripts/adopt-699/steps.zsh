#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 699 scope 2: upgrade <Harness>/.venv-runtime (RT) to the GraphTraj wheel built from this Worktree's HEAD
# (the Pi checker fixes: agentDir for its loader, the answer parser, and its own GraphTraj entry through
# bindExtensions and the built-in MCP extension), keeping graftling 0.14.0, with a complete rollback backup in
# <Harness>/tmp/699/backup (refused if it exists; older tmp/*/backup never touched).
# Run one step at a time:  zsh <this file> <00|W|I|V|R|C>
#   00  Main, read only. Dialog: none. Clean Worktree, HEAD has the Pi checker fix, RT has python/graphtraj/graphtraj-mcp,
#       graftling 0.14.0, no backup yet; records the Harness host files' hashes (antigravity-host checker settings).
#   W   Main. Dialog: none. Builds the wheel from `git archive HEAD` into <Harness>/tmp/699/wheels (SHA256SUMS, COMMIT)
#       and validates it in a scratch venv under TMPDIR (metadata, pip check, quiet_seconds default 600). RT untouched.
#   I   THE USER in a normal Terminal (or Main under the standing exception) with no host using RT. Dialog: none.
#       Backs up RT to <Harness>/tmp/699/backup/venv (diff-verified), installs the wheel --force-reinstall --no-deps
#       --no-index, then pip check, graphtraj doctor and graphtraj runtimes in <Harness>, graftling still 0.14.0.
#   V   Main (after I). Dialog: none. doctor and runtimes again; the Harness host files still name RT's python, so
#       no `configuration --write` is needed (prints the exact refresh command only if one does not); the
#       antigravity-host config.json checker settings and the other host files are byte-identical to 00's record.
#   R   THE USER (no host using RT). Dialog: none. Restores RT from the backup (the replaced venv is kept in
#       backup/after-install-<time>).
#   C   Main, after acceptance. Dialog: none. Removes <Harness>/tmp/699 except backup/ and the /tmp/*-699* trees made by
#       scripts/verify-699 (only with that script's mark). The backup stays until the user releases it.
# Rehearsal overrides (Engineer only): ADOPT699_H ADOPT699_RT ADOPT699_SCR ADOPT699_TMP
emulate -L zsh
setopt pipe_fail no_unset extended_glob
THIS=${0:A} SD=${0:A:h} STEP=${1:-}
if [[ -f $SD/HARNESS ]]; then H0=$(<$SD/HARNESS) WT0=$(<$SD/WORKTREE) RT0=$(<$SD/RT) SCR0=${SD:h:h}
else WT0=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel 2>/dev/null); H0=${WT0:h:h:h:h}; RT0=$H0/.venv-runtime; SCR0=$H0/tmp/699; fi
H=${ADOPT699_H:-$H0} WT=$WT0 RT=${ADOPT699_RT:-$RT0} SCR=${ADOPT699_SCR:-$SCR0}
TMPP=${ADOPT699_TMP:-/tmp}
RAW=$SCR/raw BK=$SCR/backup WHEELS=$SCR/wheels
# The fix this adoption carries: the Pi checker starts its own GraphTraj entry (bindExtensions), so it can read the
# task graph; the earlier agentDir fix is checked too.
FIX='await checker.bindExtensions({});' FIX0='agentDir: sdk.getAgentDir()' FIXFILE=src/graphtraj/runtimes/pi/extension.mjs
# Harness host files whose bytes must not change (checker settings and user settings).
HOSTFILES=(.graphtraj/antigravity-host/config.json .graphtraj/claude-host/config.json .claude/settings.local.json
           .agents/plugins/graphtraj/hooks.json .codex/hooks.json .codex/config.toml .mcp.json)
path=($HOME/.local/bin /opt/homebrew/bin /usr/local/bin $path)
clean() { env -i HOME=$HOME USER=${USER:-} PATH=${(j.:.)path} TERM=${TERM:-xterm} TMPDIR=${TMPDIR:-/tmp} LANG=${LANG:-en_US.UTF-8} "$@"; }
gg() { clean GIT_TERMINAL_PROMPT=0 git "$@"; }
say() { print -- "\n### $*"; }
next() { print -- "\n==> next (paste as is): $*"; }
OK=1
ck() { if [[ $1 == 0 ]]; then print -r -- "CHECK 699 $2: PASS${3:+ ($3)}"; else print -r -- "CHECK 699 $2: FAIL${3:+ ($3)}"; OK=0; fi; }
verdict() {
  if (( OK )); then print -- "\nVERDICT 699 $1: PASS"; next "$2"; return 0; fi
  print -- "\nVERDICT 699 $1: FAIL (see the FAIL and STOP lines)"; next "$3"; return 1
}
settle() { grep -qE ': FAIL|^STOP' $1 && OK=0; grep -q '^END-OF-STEP$' $1 || { print -r -- "STOP: step ended before END-OF-STEP"; OK=0; }; }
versions() { clean $RT/bin/python -I -c 'import importlib.metadata as m; print("graphtraj", m.version("graphtraj"), "| graftling", m.version("graftling"))' 2>&1; }
gfv() { clean $RT/bin/python -I -c 'import importlib.metadata as m; print(m.version("graftling"))' 2>/dev/null || true; }
# Every older rollback backup's files with size and modification time (tmp/699/backup excluded); never written.
older() { local d; for d in $H/tmp/*/backup(N/); do [[ $d == $BK ]] && continue; find $d -type f -exec stat -f '%z %m %N' {} + | sort; done; }
hashes() { local f; for f in $HOSTFILES; do if [[ -f $H/$f ]]; then print -r -- "$f $(shasum -a 256 $H/$f | cut -d' ' -f1)"; else print -r -- "$f absent"; fi; done; }
cli_checks() {  # $1 label
  local out r
  out=$(cd $H && clean $RT/bin/graphtraj doctor 2>&1); r=$?
  print -r -- "$out" | head -15 | sed "s#$H#<Harness>#g; s/^/  doctor: /"; ck $r "$1 graphtraj doctor in <Harness> exits 0"
  out=$(cd $H && clean $RT/bin/graphtraj runtimes 2>&1); r=$?
  print -r -- "$out" | head -20 | sed "s#$H#<Harness>#g; s#$HOME#<HOME>#g; s/^/  runtimes: /"; ck $r "$1 graphtraj runtimes in <Harness> exits 0"
}
mkdir -p $RAW 2>/dev/null

case $STEP in
00)
  say "00 Main, read only. Dialog: none."
  {
    [[ ${${TMPDIR:-/tmp}:A}/ != ${H:A}/* ]]; ck $? "00 TMPDIR outside the Harness"
    [[ -z $(gg -C $WT status --porcelain) ]]; ck $? "00 Worktree clean"
    gg -C $WT show HEAD:$FIXFILE | grep -q -F -- "$FIX"; ck $? "00 HEAD $(gg -C $WT rev-parse --short HEAD) has the Pi checker fix in $FIXFILE"
    print -r -- "  older backups (never touched): $(print -r -- $H/tmp/*/backup(N/) | sed "s#$H#<Harness>#g")"
    older > $RAW/backups-00.txt
    [[ -x $RT/bin/python && -x $RT/bin/graphtraj && -x $RT/bin/graphtraj-mcp ]]; ck $? "00 RT has python, graphtraj, graphtraj-mcp"
    [[ $(gfv) == 0.14.0 ]]; ck $? "00 graftling in RT is 0.14.0" "found: $(gfv)"
    [[ ! -e $BK ]]; ck $? "00 no backup at <Harness>/tmp/699/backup yet"
    print -r -- "  installed now: $(versions)"
    hashes > $RAW/hostfiles-00.txt; print -r -- "  Harness host files recorded: $(grep -vc absent $RAW/hostfiles-00.txt) present"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $RAW/00.txt
  settle $RAW/00.txt
  verdict 00 "zsh $THIS W" "fix the FAIL lines and rerun: zsh $THIS 00" ;;

W)
  say "W Main. Dialog: none. Network: none. Builds and validates the wheel; RT untouched."
  {
    T=$(gg -C $WT rev-parse HEAD)
    [[ -z $(gg -C $WT status --porcelain) ]]; ck $? "W Worktree clean"
    BUILD=$(clean $RT/bin/python -I -c 'import sys; print(sys._base_executable)'); [[ -x $BUILD ]]; ck $? "W build python resolved"
    WTMP=${${TMPDIR:-/tmp}:A}/adopt-699-W-$$; rm -rf $WTMP; mkdir -p $WTMP/src; trap "rm -rf '$WTMP'" EXIT
    rm -rf $WHEELS; mkdir -p $WHEELS
    gg -C $WT archive $T | tar -x -C $WTMP/src; ck $? "W git archive $T"
    clean $BUILD -m pip wheel -q --no-deps --no-build-isolation --no-cache-dir --disable-pip-version-check -w $WHEELS $WTMP/src 2>&1 | grep -v -i cache
    WHL=($WHEELS/graphtraj-*.whl(N)); (( $#WHL == 1 )); ck $? "W wheel ${WHL[1]:t}"
    (cd $WHEELS && shasum -a 256 *.whl > SHA256SUMS) && print -r -- "graphtraj $T" > $WHEELS/COMMIT; ck $? "W SHA256SUMS and COMMIT written"
    clean $BUILD -m venv $WTMP/venv
    RS=$(print $RT/lib/python3*/site-packages(N[1])) D=$(clean $WTMP/venv/bin/python -I -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
    for f in $RS/*(N); do case ${f:t} in graphtraj|graphtraj-*|pip|pip-*|__pycache__) ;; *) cp -Rp $f $D/;; esac; done
    clean $WTMP/venv/bin/python -m pip install -q --no-deps --no-index --disable-pip-version-check $WHL[1]; ck $? "W installed into a scratch venv seeded from RT (graftling included)"
    v=$(clean $WTMP/venv/bin/python -I - $WTMP/src/pyproject.toml $FIX $FIX0 <<'EOF'
import importlib.metadata as m, sys, tomllib
from pathlib import Path
want = tomllib.loads(Path(sys.argv[1]).read_text())['project']
assert m.version('graphtraj') == want['version'], m.version('graphtraj')
assert m.version('graftling') == '0.14.0', m.version('graftling')
from graphtraj.configuration.project_configuration import ProjectConfiguration
import graphtraj.execution.main_finalize_quiet as q
assert q.RUNTIMES == {'codex', 'claude', 'antigravity'}
import graphtraj.runtimes.pi as pi
extension = (Path(pi.__file__).parent / 'extension.mjs').read_text()
assert all(fix in extension for fix in sys.argv[2:]), 'Pi checker fix missing'
print('graphtraj', m.version('graphtraj'), 'graftling', m.version('graftling'), 'quiet module and Pi checker fix present')
EOF
); ck $? "W metadata, quiet-delay module and Pi checker fix in the wheel" "$v"
    v=$(clean $WTMP/venv/bin/python -m pip check --disable-pip-version-check 2>&1); ck $? "W pip check" "${v[1,100]}"
    clean $WTMP/venv/bin/graphtraj runtimes --help > /dev/null 2>&1; ck $? "W graphtraj runtimes --help"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $RAW/W.txt
  settle $RAW/W.txt
  verdict W "zsh $THIS I    (THE USER in a normal Terminal with no host using .venv-runtime; or Main under the standing exception)" "report $RAW/W.txt to the team" ;;

I)
  say "I THE USER (no host using .venv-runtime). Dialog: none."
  rm -f $RAW/I.started
  {
    [[ ! -e $BK ]] || { print -r -- "STOP: <Harness>/tmp/699/backup exists; a backup is never overwritten"; exit 1; }
    [[ -z $(gg -C $WT status --porcelain) ]] || { print -r -- "STOP: Worktree not clean"; exit 1; }
    T=$(gg -C $WT rev-parse HEAD)
    [[ $(<$WHEELS/COMMIT) == "graphtraj $T" ]] 2>/dev/null || { print -r -- "STOP: wheels/COMMIT does not match HEAD; run W"; exit 1; }
    (cd $WHEELS && shasum -a 256 -c SHA256SUMS > /dev/null 2>&1) || { print -r -- "STOP: SHA256SUMS check failed; run W"; exit 1; }
    WHL=($WHEELS/graphtraj-*.whl(N)); (( $#WHL == 1 )) || { print -r -- "STOP: expected one wheel"; exit 1; }
    [[ $(gfv) == 0.14.0 ]] || { print -r -- "STOP: graftling in RT is not 0.14.0"; exit 1; }
    ck 0 "I pre-install checks (backup absent, clean Worktree, wheel = $T, SHA256 ok, graftling 0.14.0)"
    mkdir -p $BK/tools && chmod 700 $BK
    cp -p $THIS $BK/tools/steps.zsh; print -r -- $H > $BK/tools/HARNESS; print -r -- $WT > $BK/tools/WORKTREE; print -r -- $RT > $BK/tools/RT
    print -r -- "before: $(versions)" > $BK/versions.txt
    cp -Rp $RT $BK/venv && diff -rq $RT $BK/venv > /dev/null; ck $? "I backup copied and diff-verified at <Harness>/tmp/699/backup/venv"
    (( OK )) || { print -r -- "STOP: backup failed; RT untouched"; exit 1; }
    touch $BK/COMPLETE $RAW/I.started
    clean $RT/bin/python -m pip install --force-reinstall --no-deps --no-index --disable-pip-version-check --no-cache-dir -q $WHL[1]; ck $? "I installed ${WHL[1]:t} (--force-reinstall --no-deps --no-index)"
    v=$(clean $RT/bin/python -m pip check --disable-pip-version-check 2>&1); ck $? "I pip check" "${v[1,100]}"
    [[ $(gfv) == 0.14.0 ]]; ck $? "I graftling still 0.14.0"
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
    [[ -e $BK/COMPLETE ]]; ck $? "V backup complete at <Harness>/tmp/699/backup"
    T=$(gg -C $WT rev-parse HEAD)
    v=$(clean $RT/bin/python -I -c 'import importlib.metadata as m, pathlib, sys, graphtraj.execution.main_finalize_quiet as q, graphtraj.runtimes.pi as pi; e = (pathlib.Path(pi.__file__).parent / "extension.mjs").read_text(); assert all(f in e for f in sys.argv[1:]), "Pi checker fix missing"; print(m.version("graphtraj"), m.version("graftling"))' $FIX $FIX0 2>&1); ck $? "V installed graphtraj/graftling, the quiet-delay module and the Pi checker fix" "$v; wheel from $T"
    cli_checks V
    hashes > $RAW/hostfiles-V.txt
    diff -q $RAW/hostfiles-00.txt $RAW/hostfiles-V.txt > /dev/null; ck $? "V Harness host files byte-identical to 00 (antigravity-host checker settings and user settings preserved)"
    older | diff -q $RAW/backups-00.txt - > /dev/null; ck $? "V older tmp/*/backup unchanged since 00 ($(wc -l < $RAW/backups-00.txt | tr -d ' ') listed files)"
    stale=(); for f in $HOSTFILES; do [[ -f $H/$f ]] || continue; grep -q 'python' $H/$f || continue; grep -o -E '/[^" ]*/bin/python[0-9.]*' $H/$f | grep -v -F -- "$RT/bin/" | grep -q . && stale+=$f; done
    (( $#stale == 0 )); ck $? "V Harness host files run RT's python, so no configuration --write is needed" "${stale[*]:-none name another python}"
    (( $#stale )) && print -r -- "  REFRESH NEEDED: run the matching public 'python -m graphtraj.runtimes.<host>.host configuration --write' with $RT/bin/python for: ${stale[*]}"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $RAW/V.txt
  settle $RAW/V.txt
  verdict V "zsh $THIS C    (after the team accepts; report $RAW/V.txt first. Backup kept; rollback: zsh $BK/tools/steps.zsh R)" "zsh $BK/tools/steps.zsh R    (if rollback is needed; report $RAW/V.txt)" ;;

R)
  say "R THE USER (no host using .venv-runtime). Dialog: none."
  {
    [[ -e $BK/COMPLETE ]] || { print -r -- "STOP: no complete backup"; exit 1; }
    KEEP=$BK/after-install-$(date +%Y%m%dT%H%M%S); mkdir -p $KEEP
    mv $RT $KEEP/venv && cp -Rp $BK/venv $RT && diff -rq $BK/venv $RT > /dev/null; ck $? "R RT restored from the backup (replaced venv in ${KEEP:t})"
    print -r -- "  restored: $(versions) | $(<$BK/versions.txt)"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $BK/R.txt
  settle $BK/R.txt
  verdict R "none: rollback complete" "report $BK/R.txt" ;;

C)
  say "C Main, after acceptance. Dialog: none. Keeps <Harness>/tmp/699/backup."
  {
    for d in $SCR/*(N) $SCR/.*(N); do [[ ${d:t} == backup ]] && continue; rm -rf $d; ck $? "C removed <Harness>/tmp/699/${d:t}"; done
    for d in $TMPP/graphtraj-699-*(N/); do if [[ -f $d/.made-by-verify-699 ]]; then rm -rf $d; ck $? "C removed $d"; else print -r -- "  $d: no verify-699 mark, left alone"; fi; done
    [[ -e $BK/COMPLETE || ! -e $BK ]]; ck $? "C backup $([[ -e $BK ]] && print kept || print 'absent (adoption not run)')"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee ${TMPDIR:-/tmp}/adopt-699-C.txt
  settle ${TMPDIR:-/tmp}/adopt-699-C.txt
  verdict C "none: cleanup done (backup kept until the user releases it)" "report this output to the team" ;;

*) print -r -- "usage: zsh $THIS 00|W|I|V|R|C"; exit 2 ;;
esac
