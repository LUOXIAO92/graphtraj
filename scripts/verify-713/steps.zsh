#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 713: real-host `npm test` of the desktop/ tree of candidate a2fc602c (dependency artifacts on Task DAG edges and
# in the inspector). Spec: docs/specs/task-dag-dependency-artifacts-v0-15-0.md §3.3. Inside an Agent Session the
# installed graphtraj-tool refuses the temporary fixture projects of desktop/tests/{projects,settings}.test.cjs, so Main
# runs this outside any Agent Session.
# Nothing here writes the Harness, the Worktree's tracked files, a user setting or the network. HEAD:desktop is exported
# with git archive to WORK=${TMPDIR:-/tmp}/graphtraj-713-<short sha> (marked); the Worktree's pre-staged, git-ignored
# desktop/node_modules is linked, never installed (the tests' esbuild scratch directories appear and vanish there).
# npm runs in a clean environment (HOME USER PATH TERM TMPDIR LANG, GRAPHTRAJ_TOOL=<Harness>/.venv-runtime/bin/
# graphtraj-tool, npm update/audit/fund checks off, offline).
# Run one step at a time:  zsh <this file> <step>
#   preflight -> T -> clean (optional)
# Every step is bounded, waits for all its work, leaves no process behind, prints CHECK/FACT lines, a VERDICT and
# LAST a ready-to-paste next command.
# Rehearsal knob (Engineer only; Main leaves it unset): VERIFY713_KEEP_ENV=1 keeps the caller's own environment for npm
#   instead of the clean one (an Agent Session's fixture tests are then expected to be refused by its gateway).
emulate -L zsh
setopt pipe_fail no_unset extended_glob
TASK=713 CAND=a2fc602cbb5c9daf07330f43b7d62aba95f54a4d LIMIT=900 NODE_MIN=22.18
THIS=${0:A} SD=${0:A:h}
WT=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel 2>/dev/null)
H=${WT:h:h:h:h}
TOOL=$H/.venv-runtime/bin/graphtraj-tool RTPY=$H/.venv-runtime/bin/python
MODULES=$WT/desktop/node_modules
TMPP=${TMPDIR:-/tmp}
STEP=${1:-}
KEEP=${VERIFY713_KEEP_ENV:-}
MARK=.made-by-verify-713
path=($HOME/.local/bin /opt/homebrew/bin /usr/local/bin $path)
OK=1
NPMQ=(npm_config_update_notifier=false npm_config_audit=false npm_config_fund=false npm_config_offline=true)
clean() { /usr/bin/env -i HOME=$HOME USER=${USER:-} PATH=${(j.:.)path} TERM=${TERM:-xterm} TMPDIR=$TMPP LANG=${LANG:-en_US.UTF-8} "$@"; }
gg() { clean GIT_TERMINAL_PROMPT=0 git -C $WT "$@"; }
# The npm environment: clean, or (rehearsal only) the caller's own; both name the runtime tool and keep npm offline.
npmenv() { if [[ -n $KEEP ]]; then /usr/bin/env GRAPHTRAJ_TOOL=$TOOL $NPMQ "$@"; else clean GRAPHTRAJ_TOOL=$TOOL $NPMQ "$@"; fi; }
# perl -e $BOUNDED <seconds> <program> <args...>: runs the program as its own process group and waits for it; on a
# timeout (exit 124) or afterwards it terminates whatever is left of that group, so nothing outlives the step.
BOUNDED='
    my $s = shift; my $pid = fork; die "fork: $!\n" unless defined $pid;
    if (!$pid) { setpgrp(0, 0); exec @ARGV or die "cannot run $ARGV[0]: $!\n"; }
    setpgrp($pid, $pid);
    my $timeout = 0;
    local $SIG{ALRM} = sub { $timeout = 1; kill "TERM", -$pid; sleep 5; kill "KILL", -$pid; };
    alarm $s; waitpid($pid, 0); my $rc = $?; alarm 0;
    my $left = kill 0, -$pid; if ($left) { kill "TERM", -$pid; sleep 2; kill "KILL", -$pid; }
    print STDERR "bounded: process group remainder terminated\n" if $left;
    if ($timeout) { print STDERR "bounded: TIMEOUT after ${s}s\n"; exit 124; }
    exit($rc & 127 ? 128 + ($rc & 127) : $rc >> 8);'
san() { sed "s#${WT:A}#<Worktree>#g; s#$WT#<Worktree>#g; s#${H:A}#<Harness>#g; s#$H#<Harness>#g; s#${TMPP:A}#<TMPDIR>#g; s#$TMPP#<TMPDIR>#g; s#$HOME#<HOME>#g"; }
say() { print -- "\n### $*"; }
next() { print -- "\n==> next (paste as is): $*"; }
ck() { if [[ $1 == 0 ]]; then print -r -- "CHECK $TASK $2: PASS${3:+ ($3)}"; else print -r -- "CHECK $TASK $2: FAIL${3:+ ($3)}"; OK=0; fi; }
fact() { print -r -- "FACT $TASK $*"; }
verdict() {
  if (( OK )); then print -- "\nVERDICT $TASK $1: PASS"; next "$2"; return 0; fi
  print -- "\nVERDICT $TASK $1: FAIL (see the FAIL lines)"; next "$3"; return 1
}
ours() { [[ ! -e $1 || -f $1/$MARK ]]; }
mark() { mkdir -p $1 && print -r -- "made by scripts/verify-713/steps.zsh at $(date '+%Y-%m-%dT%H:%M:%S%z')" > $1/$MARK; }
HEADSHA=$(gg rev-parse HEAD 2>/dev/null)
WORK=$TMPP/graphtraj-713-${HEADSHA[1,8]}
LOG=$WORK/npm-test.log
outside() { [[ ${TMPP:A}/ != ${H:A}/* ]]; }

case $STEP in
preflight)
  say "preflight (Main, read-only, about 2 s). Dialog: none. Login: none. Network: none."
  print -r -- "Worktree $(print -r -- $WT | san) | knob: ${KEEP:+KEEP_ENV }(none means Main's run)"
  [[ -n $ZSH_VERSION ]]; ck $? preflight-zsh "launched through zsh $ZSH_VERSION"
  [[ -n $WT && -d $WT/desktop ]]; ck $? preflight-worktree "$(print -r -- $WT | san) has desktop/"
  v=$(clean node --version 2>&1); r=$?
  [[ $r == 0 ]] && clean node -e 'const [a,b]=process.versions.node.split(".").map(Number),[x,y]=process.argv[1].split(".").map(Number);process.exit(a>x||(a==x&&b>=y)?0:1)' $NODE_MIN
  ck $? preflight-node "node $v (>= $NODE_MIN) at $(clean zsh -fc 'whence -p node' | san)"
  v=$(clean $NPMQ npm --version 2>&1); ck $? preflight-npm "npm $v"
  s=$(gg status --porcelain 2>&1); [[ -z $s ]]; ck $? preflight-clean "Worktree status clean${s:+: ${s[1,200]}}"
  fact "HEAD $HEADSHA ($(gg log -1 --format=%s HEAD 2>/dev/null))"
  a=$(gg rev-parse HEAD:desktop 2>&1) b=$(gg rev-parse $CAND:desktop 2>&1)
  [[ -n $a && $a == $b ]]; ck $? preflight-candidate "HEAD:desktop tree $a == candidate $CAND:desktop tree $b"
  [[ -d $MODULES && -x $MODULES/.bin/tsc && -d $MODULES/vite ]]; ck $? preflight-modules "pre-staged $(print -r -- $MODULES | san) present (tsc, vite)"
  [[ -x $TOOL ]]; ck $? preflight-tool "$(print -r -- $TOOL | san) present"
  v=$(clean $RTPY -I -c 'import importlib.metadata as m; print(m.version("graphtraj"), m.version("graftling"))' 2>&1) \
    && fact "runtime graphtraj | graftling = $v" || fact "runtime version unavailable: ${v[1,160]}"
  outside; ck $? preflight-tmpdir "TMPDIR $(print -r -- ${TMPP:A} | san) is outside the Harness"
  ours $WORK; ck $? preflight-work "work directory $(print -r -- $WORK | san) $([[ -e $WORK ]] && print 'exists, made by this script; T replaces it' || print 'absent; T creates it')"
  verdict preflight "zsh $THIS T" "fix the FAIL lines, then re-run: zsh $THIS preflight" ;;
T)
  say "T (Main): npm test of exactly HEAD:desktop in $(print -r -- $WORK | san), bounded at ${LIMIT}s. Dialog: none. Login: none. Network: none."
  [[ -n $KEEP ]] && fact "REHEARSAL: VERIFY713_KEEP_ENV=1 keeps the caller's environment (Main leaves it unset)"
  outside; ck $? T-tmpdir "TMPDIR $(print -r -- ${TMPP:A} | san) is outside the Harness"
  ours $WORK; ck $? T-work "$(print -r -- $WORK | san) absent or made by this script"
  [[ -d $MODULES ]]; ck $? T-modules "pre-staged node_modules present"
  (( OK )) || { verdict T "" "fix the FAIL lines, then re-run: zsh $THIS T"; exit 1; }
  rm -rf $WORK && mark $WORK
  gg archive --format=tar HEAD desktop | /usr/bin/tar -x -C $WORK; ck $? T-export "git archive HEAD desktop ($HEADSHA, desktop tree $(gg rev-parse HEAD:desktop))"
  ln -s $MODULES $WORK/desktop/node_modules; ck $? T-link "node_modules linked to the Worktree's pre-staged copy (no install)"
  (( OK )) || { verdict T "" "report this output to the team"; exit 1; }
  start=$SECONDS
  (cd $WORK/desktop && npmenv /usr/bin/perl -e $BOUNDED $LIMIT npm test) > $LOG 2>&1
  rc=$?
  fact "npm test exit $rc after $(( SECONDS - start )) s; full console: $(print -r -- $LOG | san)"
  count() { sed -n "s/^ℹ $1 \([0-9][0-9]*\)\$/\1/p" $LOG | tail -1; }
  n_tests=$(count tests) n_fail=$(count fail)
  fact "node --test: tests ${n_tests:-?} pass $(count pass) fail ${n_fail:-?} cancelled $(count cancelled) skipped $(count skipped) todo $(count todo)"
  grep -q 'built in' $LOG; ck $? T-build "tsc and vite build completed ($(grep -m1 -o '✓ built in [0-9.]*m*s' $LOG || print 'no vite line'))"
  # Failing test names, each with its first error line, from node's closing summary.
  failing=$(sed -n '/^✖ failing tests:/,$p' $LOG | grep -E '^✖ |^  [A-Za-z]*Error' | grep -v '^✖ failing tests:' | cut -c1-240 | san)
  [[ -n $failing ]] && { fact "failing tests:"; print -r -- $failing | sed 's/^/  /'; }
  grep '^bounded:' $LOG | sed "s/^/FACT $TASK /"
  [[ $rc == 0 ]]; ck $? T-exit "npm test exit $rc"
  [[ ${n_fail:-x} == 0 && -n ${n_tests:-} ]]; ck $? T-fail "fail = ${n_fail:-?} of ${n_tests:-?} tests"
  verdict T "zsh $THIS clean    (optional; removes only $WORK)" "report this output and $LOG to the team" ;;
clean)
  say "clean (optional): removes only this script's marked work directory"
  if [[ -f $WORK/$MARK ]]; then rm -rf $WORK; ck $? clean "$(print -r -- $WORK | san) removed"
  else print -r -- "  $(print -r -- $WORK | san): no mark or absent, left alone"; fi
  verdict clean "nothing further for Task 713 verification; report the T output to the team" "report this output to the team" ;;
*) print -r -- "usage: zsh $THIS preflight|T|clean"; exit 2 ;;
esac
