#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 733: end-to-end verification of graphtraj 0.16.0 | graftling 0.14.4 as installed in <Harness>/.venv-runtime (RT,
# upgraded by scripts/adopt-733).
# Spec: docs/specs/one-command-project-setup-multiscale-github-dag-and-causal-convergence-v0-16-0.md.
# Nothing here writes user home configs (~/.codex, ~/.claude, ~/.gemini, ~/.pi, ~/.dsh, ~/.graphtraj) or Harness state.
# Directories: /tmp/verify-733-setup, /tmp/verify-733-graph, /tmp/verify-733-backup, and evidence in
# <Harness>/tmp/733/verify; all marked. Cleanup removes only marked directories and keeps every tmp/*/backup.
# Run one step at a time:  zsh <this file> <step>
#   preflight -> setup -> graph -> backup -> cleanup
#   (then: zsh scripts/adopt-733/steps.zsh C)
# Every step waits for all its work, prints CHECK/FACT lines, a VERDICT and LAST a ready-to-paste next command.
# Dialog: none in every step. Network: none in every step.
# Rehearsal overrides (Engineer only; Main leaves them unset):
#   VERIFY733_H VERIFY733_RT VERIFY733_TMP VERIFY733_ROOT
emulate -L zsh
setopt pipe_fail no_unset extended_glob
TASK=733 PNEW=0.16.0 GNEW=0.14.4
THIS=${0:A} SD=${0:A:h}
WT=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel 2>/dev/null)
H=${VERIFY733_H:-${WT:h:h:h:h}}
RT=${VERIFY733_RT:-$H/.venv-runtime}; PY=$RT/bin/python GT=$RT/bin/graphtraj MCP=$RT/bin/graphtraj-mcp
TMPP=${VERIFY733_TMP:-/tmp}
ROOT=${VERIFY733_ROOT:-$H/tmp/733/verify}
SETUPD=$TMPP/verify-733-setup GRAPHD=$TMPP/verify-733-graph BACKUPD=$TMPP/verify-733-backup
MARK=.made-by-verify-733
STEP=${1:-}
path=($HOME/.local/bin /opt/homebrew/bin /usr/local/bin $path)
OK=1
clean() { env -i HOME=$HOME USER=${USER:-} PATH=${(j.:.)path} TERM=${TERM:-xterm} TMPDIR=${TMPDIR:-/tmp} LANG=${LANG:-en_US.UTF-8} "$@"; }
bounded() { local s=$1; shift; clean /usr/bin/perl -e 'alarm shift; exec @ARGV or die "cannot run $ARGV[0]: $!\n"' $s "$@"; }
helper() { bounded 600 $PY -I $SD/v733.py "$@"; }
san() { sed "s#${H:A}#<Harness>#g; s#$H#<Harness>#g; s#${TMPP:A}/verify-733#<TMP>/verify-733#g; s#$TMPP/verify-733#<TMP>/verify-733#g; s#$HOME#<HOME>#g"; }
say() { print -- "\n### $*"; }
next() { print -- "\n==> next (paste as is): $*"; }
ck() { if [[ $1 == 0 ]]; then print -r -- "CHECK $TASK $2: PASS${3:+ ($3)}"; else print -r -- "CHECK $TASK $2: FAIL${3:+ ($3)}"; OK=0; fi; }
verdict() {
  if (( OK )); then print -- "\nVERDICT $TASK $1: PASS"; next "$2"; return 0; fi
  print -- "\nVERDICT $TASK $1: FAIL (see the FAIL lines)"; next "$3"; return 1
}
checks() { local label=$1 line; while IFS= read -r line; do
  case $line in PASS\ *) ck 0 "$label ${line#PASS }";; FAIL\ *) ck 1 "$label ${line#FAIL }";;
    FACT\ *) print -r -- "FACT $TASK ${line#FACT }";; *) print -r -- "  $line";; esac; done; }
hc() { local label=$1 r; shift; helper "$@" 2>&1 | san | checks $label; r=${pipestatus[1]}; (( r == 0 )) || ck 1 "$label helper exited $r"; }
ours() { [[ ! -e $1 || -f $1/$MARK ]]; }
mark() { mkdir -p $1 && print -r -- "made by scripts/verify-733/steps.zsh at $(date '+%Y-%m-%dT%H:%M:%S%z')" > $1/$MARK; }
need() { local d; for d in "$@"; do [[ -f $d/$MARK ]] || { print -r -- "STOP: $(print -r -- $d | san) missing; run preflight first"; exit 1; }; done; }
leftovers() { /usr/bin/pgrep -fl "verify-733-" 2>/dev/null | grep -v -e pgrep -e "steps.zsh" || true; }
remove() { chmod -R u+w $1 2>/dev/null; rm -rf $1; }

case $STEP in
preflight)
  say "preflight (Main). Dialog: none. Network: none. Initializes only marked $(print -r -- $SETUPD $GRAPHD $BACKUPD $ROOT | san)."
  print -r -- "Worktree $(print -r -- $WT | san) | knobs: ${VERIFY733_H:+H }${VERIFY733_RT:+RT }${VERIFY733_TMP:+TMP }${VERIFY733_ROOT:+ROOT }(none means Main's run)"
  [[ ${${TMPDIR:-/tmp}:A}/ != ${H:A}/* ]]; ck $? preflight-tmpdir "TMPDIR outside the Harness"
  v=$(clean $PY -I -c 'import importlib.metadata as m; print(m.version("graphtraj"), m.version("graftling"))' 2>&1); [[ $v == "$PNEW $GNEW" ]]; ck $? preflight-rt "RT graphtraj | graftling = $v (scripts/adopt-733 I done)"
  v=$(bounded 30 $GT --version 2>&1); [[ $v == "graphtraj $PNEW"$'\n'"graftling $GNEW" ]]; ck $? preflight-gt-version "graphtraj --version prints graphtraj $PNEW and graftling $GNEW"
  [[ -x $MCP ]]; ck $? preflight-mcp "graphtraj-mcp executable present"
  v=$(bounded 30 git --version 2>&1 | head -1); ck $? preflight-git "git available: $v"
  print -r -- "FACT $TASK git version: $v"
  for d in $ROOT $SETUPD $GRAPHD $BACKUPD; do ours $d; ck $? preflight-target "$(print -r -- $d | san) $([[ -e $d ]] && print 'exists, made by this script' || print absent)"; done
  (( OK )) || { verdict preflight "" "fix the FAIL lines; nothing was created"; exit 1; }
  for d in $ROOT $SETUPD $GRAPHD $BACKUPD; do remove $d; done
  mark $ROOT; mark $SETUPD; mark $GRAPHD; mark $BACKUPD
  verdict preflight "zsh $THIS setup" "report this output to the team; then: zsh $THIS cleanup" ;;

setup)
  say "setup (Main). Dialog: none. Network: none. Verifies one-command graphtraj setup (--init-git, 5 hosts, roles, AGENTS.md, --backup-repo auto, --sync-dev, doctor) and symmetric graphtraj uninstall."
  need $SETUPD $ROOT; E=$ROOT/setup; mkdir -p $E
  hc setup setup $SETUPD $E $PY $GT
  print -r -- "  evidence: $(print -r -- $E | san)"
  v=$(leftovers); [[ -z $v ]]; ck $? setup-processes "no leftover verify-733 process"
  verdict setup "zsh $THIS graph" "report this output and $(print -r -- $E | san) to the team; then: zsh $THIS cleanup" ;;

graph)
  say "graph (Main). Dialog: none. Network: none. Verifies 0.16.0 CLI & MCP atomic batch task_register, local Summary hierarchy constraint, Option B parallel frontier, task_complete convergence & cancelled branch, and cross-stage fork rejection."
  need $GRAPHD $ROOT; E=$ROOT/graph; mkdir -p $E
  hc graph graph $GRAPHD $E $PY $GT $MCP
  print -r -- "  evidence: $(print -r -- $E | san)"
  v=$(leftovers); [[ -z $v ]]; ck $? graph-processes "no leftover verify-733 process"
  verdict graph "zsh $THIS backup" "report this output and $(print -r -- $E | san) to the team; then: zsh $THIS cleanup" ;;

backup)
  say "backup (Main). Dialog: none. Network: none. Verifies 0.16.0 zero-arg default-repo batch backup + single-task cascade against controlled local gh stand-in: Macro Overview (>25 history folding), Meso Local Summary DAG + Sub-issues, Micro collapsed 1-hop subgraph, clickable #N links, and dual-repo isolation."
  need $BACKUPD $ROOT; E=$ROOT/backup; mkdir -p $E
  hc backup backup $BACKUPD $E $PY $GT
  print -r -- "  evidence: $(print -r -- $E | san)"
  v=$(leftovers); [[ -z $v ]]; ck $? backup-processes "no leftover verify-733 process"
  verdict backup "zsh $THIS cleanup" "report this output and $(print -r -- $E | san) to the team; then: zsh $THIS cleanup" ;;

cleanup)
  say "cleanup (Main). Dialog: none. Removes marked /tmp/verify-733-* dirs and <Harness>/tmp/733/verify, keeping every tmp/*/backup untouched."
  for i in {1..10}; do [[ -z $(leftovers) ]] && break; sleep 1; done
  v=$(leftovers)
  if [[ -n $v ]]; then /usr/bin/pkill -f "verify-733-" 2>/dev/null; sleep 1; v=$(leftovers); fi
  [[ -z $v ]]; ck $? cleanup-processes "no process names a verify-733 path${v:+: $(print -r -- $v | tr '\n' ';' | cut -c1-200 | san)}"
  for d in $SETUPD $GRAPHD $BACKUPD $ROOT; do
    if [[ -f $d/$MARK ]]; then remove $d; [[ ! -e $d ]]; ck $? cleanup "$(print -r -- $d | san) removed"
    else print -r -- "  $(print -r -- $d | san): no mark or absent, left alone"; fi
  done
  for d in $TMPP/verify-733-*(N/); do print -r -- "  $d: still present (no verify-733 mark), left alone"; done
  S=${ROOT:h}
  if [[ $S == */tmp/733 && -d $S ]]; then
    for d in $S/*(N) $S/.*(N); do [[ ${d:t} == (backup|raw|wheels) ]] && continue; remove $d; ck $? cleanup "$(print -r -- $d | san) removed"; done
    left=($S/*(N) $S/.*(N)); print -r -- "  <Harness>/tmp/733 holds: ${${left:t}:-nothing} (raw and wheels go with scripts/adopt-733 C)"
  fi
  older=($H/tmp/*/backup(N/)); print -r -- "FACT $TASK backups kept: $(print -r -- $older | san)"
  verdict cleanup "zsh $WT/scripts/adopt-733/steps.zsh C    (after acceptance; rollback stays available: zsh ${ROOT:h}/backup/tools/steps.zsh R)" "report this output to the team" ;;

*) print -r -- "usage: zsh $THIS preflight|setup|graph|backup|cleanup"; exit 2 ;;
esac
