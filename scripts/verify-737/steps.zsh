#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 737: end-to-end verification of graphtraj 0.16.1 | graftling 0.14.4 as installed in <Harness>/.venv-runtime (RT,
# upgraded by scripts/adopt-737).
# Spec: docs/specs/unattended-budget-extension-json-revision-export-and-partial-revise-v0-16-1.md.
# Nothing here writes user home configs (~/.codex, ~/.claude, ~/.gemini, ~/.pi, ~/.dsh, ~/.graphtraj) or Harness state.
# Directories: /tmp/verify-737-budget, /tmp/verify-737-revision, and evidence in <Harness>/tmp/737/verify; all marked.
# Cleanup removes only marked directories and keeps every tmp/*/backup.
# Run one step at a time:  zsh <this file> <step>
#   preflight -> budget -> revision -> cleanup
#   (then: zsh scripts/adopt-737/steps.zsh C)
# Every step waits for all its work, prints CHECK/FACT lines, a VERDICT and LAST a ready-to-paste next command.
# Dialog: none in every step. Network: none in every step.
# Rehearsal overrides (Engineer only; Main leaves them unset):
#   VERIFY737_H VERIFY737_RT VERIFY737_TMP VERIFY737_ROOT
emulate -L zsh
setopt pipe_fail no_unset extended_glob
TASK=737 PNEW=0.16.1 GNEW=0.14.4
THIS=${0:A} SD=${0:A:h}
WT=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel 2>/dev/null)
H=${VERIFY737_H:-${WT:h:h:h:h}}
RT=${VERIFY737_RT:-$H/.venv-runtime}; PY=$RT/bin/python GT=$RT/bin/graphtraj MCP=$RT/bin/graphtraj-mcp
TMPP=${VERIFY737_TMP:-/tmp}
ROOT=${VERIFY737_ROOT:-$H/tmp/737/verify}
BUDGETD=$TMPP/verify-737-budget REVISIOND=$TMPP/verify-737-revision
MARK=.made-by-verify-737
STEP=${1:-}
path=($HOME/.local/bin /opt/homebrew/bin /usr/local/bin $path)
OK=1
clean() { env -i HOME=$HOME USER=${USER:-} PATH=${(j.:.)path} TERM=${TERM:-xterm} TMPDIR=${TMPDIR:-/tmp} LANG=${LANG:-en_US.UTF-8} "$@"; }
bounded() { local s=$1; shift; clean /usr/bin/perl -e 'alarm shift; exec @ARGV or die "cannot run $ARGV[0]: $!\n"' $s "$@"; }
helper() { bounded 600 $PY -I $SD/v737.py "$@"; }
san() { sed "s#${H:A}#<Harness>#g; s#$H#<Harness>#g; s#${TMPP:A}/verify-737#<TMP>/verify-737#g; s#$TMPP/verify-737#<TMP>/verify-737#g; s#$HOME#<HOME>#g"; }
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
mark() { mkdir -p $1 && print -r -- "made by scripts/verify-737/steps.zsh at $(date '+%Y-%m-%dT%H:%M:%S%z')" > $1/$MARK; }
need() { local d; for d in "$@"; do [[ -f $d/$MARK ]] || { print -r -- "STOP: $(print -r -- $d | san) missing; run preflight first"; exit 1; }; done; }
leftovers() { /usr/bin/pgrep -fl "verify-737-" 2>/dev/null | grep -v -e pgrep -e "steps.zsh" || true; }
remove() { chmod -R u+w $1 2>/dev/null; rm -rf $1; }

case $STEP in
preflight)
  say "preflight (Main). Dialog: none. Network: none. Initializes only marked $(print -r -- $BUDGETD $REVISIOND $ROOT | san)."
  print -r -- "Worktree $(print -r -- $WT | san) | knobs: ${VERIFY737_H:+H }${VERIFY737_RT:+RT }${VERIFY737_TMP:+TMP }${VERIFY737_ROOT:+ROOT }(none means Main's run)"
  [[ ${${TMPDIR:-/tmp}:A}/ != ${H:A}/* ]]; ck $? preflight-tmpdir "TMPDIR outside the Harness"
  v=$(clean $PY -I -c 'import importlib.metadata as m; print(m.version("graphtraj"), m.version("graftling"))' 2>&1); [[ $v == "$PNEW $GNEW" ]]; ck $? preflight-rt "RT graphtraj | graftling = $v (scripts/adopt-737 I done)"
  v=$(bounded 30 $GT --version 2>&1); [[ $v == "graphtraj $PNEW"$'\n'"graftling $GNEW" ]]; ck $? preflight-gt-version "graphtraj --version prints graphtraj $PNEW and graftling $GNEW"
  [[ -x $MCP ]]; ck $? preflight-mcp "graphtraj-mcp executable present"
  v=$(bounded 30 git --version 2>&1 | head -1); ck $? preflight-git "git available: $v"
  print -r -- "FACT $TASK git version: $v"
  for d in $ROOT $BUDGETD $REVISIOND; do ours $d; ck $? preflight-target "$(print -r -- $d | san) $([[ -e $d ]] && print 'exists, made by this script' || print absent)"; done
  (( OK )) || { verdict preflight "" "fix the FAIL lines; nothing was created"; exit 1; }
  for d in $ROOT $BUDGETD $REVISIOND; do remove $d; done
  mark $ROOT; mark $BUDGETD; mark $REVISIOND
  verdict preflight "zsh $THIS budget" "report this output to the team; then: zsh $THIS cleanup" ;;

budget)
  say "budget (Main). Dialog: none. Network: none. Verifies 0.16.1 CLI & MCP unattended task_extend_budget (pre-dispatch, live running & stopped with --resume), placeholder-reason rejection, child authority-denied rejection, starter AGENTS.md guidance, and GitHub backup +N min approved rendering."
  need $BUDGETD $ROOT; E=$ROOT/budget; mkdir -p $E
  hc budget budget $BUDGETD $E $PY $GT $MCP
  print -r -- "  evidence: $(print -r -- $E | san)"
  v=$(leftovers); [[ -z $v ]]; ck $? budget-processes "no leftover verify-737 process"
  verdict budget "zsh $THIS revision" "report this output and $(print -r -- $E | san) to the team; then: zsh $THIS cleanup" ;;

revision)
  say "revision (Main). Dialog: none. Network: none. Verifies 0.16.1 task_graph --export-revision / MCP export_file -> Python .replace() -> task_revise(arguments_file), partial-field task_revise, --*-file .json/.yml help, and --json output across CLI commands."
  need $REVISIOND $ROOT; E=$ROOT/revision; mkdir -p $E
  hc revision revision $REVISIOND $E $PY $GT $MCP
  print -r -- "  evidence: $(print -r -- $E | san)"
  v=$(leftovers); [[ -z $v ]]; ck $? revision-processes "no leftover verify-737 process"
  verdict revision "zsh $THIS cleanup" "report this output and $(print -r -- $E | san) to the team; then: zsh $THIS cleanup" ;;

cleanup)
  say "cleanup (Main). Dialog: none. Removes marked /tmp/verify-737-* dirs and <Harness>/tmp/737/verify, keeping every tmp/*/backup untouched."
  for i in {1..10}; do [[ -z $(leftovers) ]] && break; sleep 1; done
  v=$(leftovers)
  if [[ -n $v ]]; then /usr/bin/pkill -f "verify-737-" 2>/dev/null; sleep 1; v=$(leftovers); fi
  [[ -z $v ]]; ck $? cleanup-processes "no process names a verify-737 path${v:+: $(print -r -- $v | tr '\n' ';' | cut -c1-200 | san)}"
  for d in $BUDGETD $REVISIOND $ROOT; do
    if [[ -f $d/$MARK ]]; then remove $d; [[ ! -e $d ]]; ck $? cleanup "$(print -r -- $d | san) removed"
    else print -r -- "  $(print -r -- $d | san): no mark or absent, left alone"; fi
  done
  for d in $TMPP/verify-737-*(N/); do print -r -- "  $d: still present (no verify-737 mark), left alone"; done
  S=${ROOT:h}
  if [[ $S == */tmp/737 && -d $S ]]; then
    for d in $S/*(N) $S/.*(N); do [[ ${d:t} == (backup|raw|wheels) ]] && continue; remove $d; ck $? cleanup "$(print -r -- $d | san) removed"; done
    left=($S/*(N) $S/.*(N)); print -r -- "  <Harness>/tmp/737 holds: ${${left:t}:-nothing} (raw and wheels go with scripts/adopt-737 C)"
  fi
  older=($H/tmp/*/backup(N/)); print -r -- "FACT $TASK backups kept: $(print -r -- $older | san)"
  verdict cleanup "zsh $WT/scripts/adopt-737/steps.zsh C    (after acceptance; rollback stays available: zsh ${ROOT:h}/backup/tools/steps.zsh R)" "report this output to the team" ;;

*) print -r -- "usage: zsh $THIS preflight|budget|revision|cleanup"; exit 2 ;;
esac
