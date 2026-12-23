#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 748: end-to-end verification of graphtraj 0.16.3 | graftling 0.14.7 as installed in <Harness>/.venv-runtime (RT,
# upgraded by scripts/adopt-748).
# Spec: docs/specs/fix-684-antigravity-wsl-auth-and-host-archiving-v0-16-3.md.
# Nothing here writes user home configs (~/.codex, ~/.claude, ~/.gemini, ~/.pi, ~/.dsh, ~/.graphtraj) or Harness state.
# Directories: /tmp/verify-748-retire, /tmp/verify-748-isolation, and evidence in <Harness>/tmp/748/verify; all marked.
# Cleanup removes only marked directories and keeps every tmp/*/backup.
# Run one step at a time:  zsh <this file> <step>
#   preflight -> retire678 -> isolation -> cleanup
#   (then: zsh scripts/adopt-748/steps.zsh C)
# Every step waits for all its work, prints CHECK/FACT lines, a VERDICT and LAST a ready-to-paste next command.
# Dialog: none in every step. Network: none in every step.
# Rehearsal overrides (Engineer only; Main leaves them unset):
#   VERIFY748_H VERIFY748_RT VERIFY748_TMP VERIFY748_ROOT
emulate -L zsh
setopt pipe_fail no_unset extended_glob
TASK=748 PNEW=0.16.3 GNEW=0.14.7
THIS=${0:A} SD=${0:A:h}
WT=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel 2>/dev/null)
H=${VERIFY748_H:-${WT:h:h:h:h}}
RT=${VERIFY748_RT:-$H/.venv-runtime}; PY=$RT/bin/python GT=$RT/bin/graphtraj MCP=$RT/bin/graphtraj-mcp
TMPP=${VERIFY748_TMP:-/tmp}
ROOT=${VERIFY748_ROOT:-$H/tmp/748/verify}
RETIRED=$TMPP/verify-748-retire ISOLATED=$TMPP/verify-748-isolation
MARK=.made-by-verify-748
STEP=${1:-}
path=($HOME/.local/bin /opt/homebrew/bin /usr/local/bin $path)
OK=1
clean() { env -i HOME=$HOME USER=${USER:-} PATH=${(j.:.)path} TERM=${TERM:-xterm} TMPDIR=${TMPDIR:-/tmp} LANG=${LANG:-en_US.UTF-8} "$@"; }
bounded() { local s=$1; shift; clean /usr/bin/perl -e 'alarm shift; exec @ARGV or die "cannot run $ARGV[0]: $!\n"' $s "$@"; }
helper() { bounded 600 $PY -I $SD/v748.py "$@"; }
san() { sed "s#${H:A}#<Harness>#g; s#$H#<Harness>#g; s#${TMPP:A}/verify-748#<TMP>/verify-748#g; s#$TMPP/verify-748#<TMP>/verify-748#g; s#$HOME#<HOME>#g"; }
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
mark() { mkdir -p $1 && print -r -- "made by scripts/verify-748/steps.zsh at $(date '+%Y-%m-%dT%H:%M:%S%z')" > $1/$MARK; }
need() { local d; for d in "$@"; do [[ -f $d/$MARK ]] || { print -r -- "STOP: $(print -r -- $d | san) missing; run preflight first"; exit 1; }; done; }
leftovers() { /usr/bin/pgrep -fl "verify-748-" 2>/dev/null | grep -v -e pgrep -e "steps.zsh" || true; }
remove() { chmod -R u+w $1 2>/dev/null; rm -rf $1; }

case $STEP in
preflight)
  say "preflight (Main). Dialog: none. Network: none. Initializes only marked $(print -r -- $RETIRED $ISOLATED $ROOT | san)."
  print -r -- "Worktree $(print -r -- $WT | san) | knobs: ${VERIFY748_H:+H }${VERIFY748_RT:+RT }${VERIFY748_TMP:+TMP }${VERIFY748_ROOT:+ROOT }(none means Main's run)"
  [[ ${${TMPDIR:-/tmp}:A}/ != ${H:A}/* ]]; ck $? preflight-tmpdir "TMPDIR outside the Harness"
  v=$(clean $PY -I -c 'import importlib.metadata as m; print(m.version("graphtraj"), m.version("graftling"))' 2>&1); [[ $v == "$PNEW $GNEW" ]]; ck $? preflight-rt "RT graphtraj | graftling = $v (scripts/adopt-748 I done)"
  v=$(bounded 30 $GT --version 2>&1); [[ $v == "graphtraj $PNEW"$'\n'"graftling $GNEW" ]]; ck $? preflight-gt-version "graphtraj --version prints graphtraj $PNEW and graftling $GNEW"
  [[ -x $MCP ]]; ck $? preflight-mcp "graphtraj-mcp executable present"
  v=$(bounded 30 git --version 2>&1 | head -1); ck $? preflight-git "git available: $v"
  print -r -- "FACT $TASK git version: $v"
  if agy_bin=$(clean /usr/bin/which agy 2>/dev/null); then
    av=$(bounded 15 "$agy_bin" --version 2>&1 | head -1 || true)
    print -r -- "FACT $TASK agy available (read-only check): ${av:-unknown}"
  else
    print -r -- "FACT $TASK agy not on PATH (read-only check)"
  fi
  for d in $ROOT $RETIRED $ISOLATED; do ours $d; ck $? preflight-target "$(print -r -- $d | san) $([[ -e $d ]] && print 'exists, made by this script' || print absent)"; done
  (( OK )) || { verdict preflight "" "fix the FAIL lines; nothing was created"; exit 1; }
  for d in $ROOT $RETIRED $ISOLATED; do remove $d; done
  mark $ROOT; mark $RETIRED; mark $ISOLATED
  verdict preflight "zsh $THIS retire678" "report this output to the team; then: zsh $THIS cleanup" ;;

retire678)
  say "retire678 (Main). Dialog: none. Network: none. Verifies #678 undecided retire refusal (undecided-submission), retired-member decide_result recovery (accepted & rejected), and compact worldline_append MCP + CLI receipts."
  need $RETIRED $ROOT; E=$ROOT/retire678; mkdir -p $E
  hc retire678 retire678 $RETIRED $E $PY $GT $MCP
  print -r -- "  evidence: $(print -r -- $E | san)"
  v=$(leftovers); [[ -z $v ]]; ck $? retire678-processes "no leftover verify-748 process"
  verdict retire678 "zsh $THIS isolation" "report this output and $(print -r -- $E | san) to the team; then: zsh $THIS cleanup" ;;

isolation)
  say "isolation (Main). Dialog: none. Network: none. Verifies Linux/WSL2 default-store-only Antigravity auth, dual-boundary archiving, list_models, notice_push member archiving, finalize.check immediate archiving & cleanup, retire/sessions clean DeleteConversation & empty legacy sweep, 0.14.5/0.14.6 graftling-children resume fallback, pre-filter wakeup cap (2), and 5-Runtime fail-closed sessions clean."
  need $ISOLATED $ROOT; E=$ROOT/isolation; mkdir -p $E
  hc isolation isolation $ISOLATED $E $PY $GT $MCP
  print -r -- "  evidence: $(print -r -- $E | san)"
  v=$(leftovers); [[ -z $v ]]; ck $? isolation-processes "no leftover verify-748 process"
  verdict isolation "zsh $THIS cleanup" "report this output and $(print -r -- $E | san) to the team; then: zsh $THIS cleanup" ;;

cleanup)
  say "cleanup (Main). Dialog: none. Removes marked /tmp/verify-748-* dirs and <Harness>/tmp/748/verify, keeping every tmp/*/backup untouched."
  for i in {1..10}; do [[ -z $(leftovers) ]] && break; sleep 1; done
  v=$(leftovers)
  if [[ -n $v ]]; then /usr/bin/pkill -f "verify-748-" 2>/dev/null; sleep 1; v=$(leftovers); fi
  [[ -z $v ]]; ck $? cleanup-processes "no process names a verify-748 path${v:+: $(print -r -- $v | tr '\n' ';' | cut -c1-200 | san)}"
  for d in $RETIRED $ISOLATED $ROOT; do
    if [[ -f $d/$MARK ]]; then remove $d; [[ ! -e $d ]]; ck $? cleanup "$(print -r -- $d | san) removed"
    else print -r -- "  $(print -r -- $d | san): no mark or absent, left alone"; fi
  done
  for d in $TMPP/verify-748-*(N/); do print -r -- "  $d: still present (no verify-748 mark), left alone"; done
  S=${ROOT:h}
  if [[ $S == */tmp/748 && -d $S ]]; then
    for d in $S/*(N) $S/.*(N); do [[ ${d:t} == (backup|raw|wheels) ]] && continue; remove $d; ck $? cleanup "$(print -r -- $d | san) removed"; done
    left=($S/*(N) $S/.*(N)); print -r -- "  <Harness>/tmp/748 holds: ${${left:t}:-nothing} (raw and wheels go with scripts/adopt-748 C)"
  fi
  older=($H/tmp/*/backup(N/)); print -r -- "FACT $TASK backups kept: $(print -r -- $older | san)"
  verdict cleanup "zsh $WT/scripts/adopt-748/steps.zsh C    (after acceptance; rollback stays available: zsh ${ROOT:h}/backup/tools/steps.zsh R)" "report this output to the team" ;;

*) print -r -- "usage: zsh $THIS preflight|retire678|isolation|cleanup"; exit 2 ;;
esac
