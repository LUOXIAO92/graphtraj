#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 717 scope 3: real-host checks of graphtraj 0.15.1 | graftling 0.14.3 as installed in <Harness>/.venv-runtime (RT,
# upgraded by scripts/adopt-717) with this machine's real pi 1.9.0 and srt. Spec:
# docs/specs/pi-1-9-sandbox-and-worktree-cli-root-v0-15-1.md (#655 items 1-3 and the derived-Worktree CLI root).
# Nothing here writes ~/.pi, ~/.graphtraj, ~/.claude.json, Conda or system Python; the Harness is not used as a project.
# Pi runs use an ISOLATED Pi agent directory (models.json with loopback providers, auth.json with the selected provider
# and a decoy, no api_key_env and no base_url) and a loopback mock provider the helper serves, so no cloud quota is used.
# Directories: /tmp/graphtraj-717-repo (single repository with committed .graphtraj/config.yml and roles.yml),
# /tmp/graphtraj-717-pi (item 1) and /tmp/graphtraj-717-home (item 2) with their own agent/data/work, the Pi 1.9.0
# package copied under the Home at <Harness>/tmp/717/home-pi, and evidence in <Harness>/tmp/717/verify; all marked.
# Pi children are created through RT's graftling AgentControl with the public graftling.pi.host.pi_child_driver (the
# real PiExecution: real pi, real srt locked profile); the helper v717.py beside this file runs in RT's python (-I).
# Run one step at a time:  zsh <this file> <step>
#   preflight -> item1 -> item2 -> item3 -> item4 -> [item1-real] -> cleanup   (then: zsh scripts/adopt-717/steps.zsh C)
# Every step waits for all its work, prints CHECK/FACT lines, a VERDICT and LAST a ready-to-paste next command.
# Dialog: none in every step (no native review dialog: the Pi children run headless with Pi's own tools unused).
# Required from Main's environment for preflight and items 1-3 (no path is written in these files):
#   VERIFY717_SANDBOX_PYTHON  a python that imports agent_sandbox (the Pi child's launch.py runs in it)
#   VERIFY717_SANDBOX_PATH    a PATH that holds srt and node (the Pi child's sandbox_path)
# Optional: VERIFY717_REAL_MODEL=<provider>/<model> and VERIFY717_REAL_AGENT_DIR (default: the native Pi agent
#   directory) for item1-real, one real-model run with the native stored login (read only; never written);
#   VERIFY717_PI_LOCAL_BINDING=0 to run the mock provider without pi.allow_local_binding (default 1: the child may
#   reach the loopback provider).
# Rehearsal knobs (Engineer only; Main leaves them unset): VERIFY717_H VERIFY717_RT VERIFY717_TMP VERIFY717_ROOT
#   VERIFY717_HOMEPI
emulate -L zsh
setopt pipe_fail no_unset extended_glob
TASK=717 WANT_PI=1.9.0 PNEW=0.15.1 GNEW=0.14.3
THIS=${0:A} SD=${0:A:h}
WT=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel 2>/dev/null)
H=${VERIFY717_H:-${WT:h:h:h:h}}
RT=${VERIFY717_RT:-$H/.venv-runtime}; PY=$RT/bin/python GT=$RT/bin/graphtraj
TMPP=${VERIFY717_TMP:-/tmp}
ROOT=${VERIFY717_ROOT:-$H/tmp/717/verify}
HOMEPI=${VERIFY717_HOMEPI:-$H/tmp/717/home-pi}
P=$TMPP/graphtraj-717-repo PI1=$TMPP/graphtraj-717-pi PI2=$TMPP/graphtraj-717-home
MARK=.made-by-verify-717
SBP=${VERIFY717_SANDBOX_PYTHON:-} SBX=${VERIFY717_SANDBOX_PATH:-}
REAL=${VERIFY717_REAL_MODEL:-} REALDIR=${VERIFY717_REAL_AGENT_DIR:-}
LB=${VERIFY717_PI_LOCAL_BINDING:-1}
STEP=${1:-}
path=($HOME/.local/bin /opt/homebrew/bin /usr/local/bin $path)
OK=1
clean() { env -i HOME=$HOME USER=${USER:-} PATH=${(j.:.)path} TERM=${TERM:-xterm} TMPDIR=${TMPDIR:-/tmp} LANG=${LANG:-en_US.UTF-8} "$@"; }
# bounded <seconds> <program> <args...>: perl runs the program in the clean environment under an alarm.
bounded() { local s=$1; shift; clean /usr/bin/perl -e 'alarm shift; exec @ARGV or die "cannot run $ARGV[0]: $!\n"' $s "$@"; }
helper() { bounded 2400 $PY -I $SD/v717.py "$@"; }
san() { sed "s#${H:A}#<Harness>#g; s#$H#<Harness>#g; s#${TMPP:A}/graphtraj-717#<TMP>/graphtraj-717#g; s#$TMPP/graphtraj-717#<TMP>/graphtraj-717#g; s#$HOME#<HOME>#g"; }
say() { print -- "\n### $*"; }
envs() { print -r -- "VERIFY717_SANDBOX_PYTHON=${(q)SBP} VERIFY717_SANDBOX_PATH=${(q)SBX}${REAL:+ VERIFY717_REAL_MODEL=${(q)REAL}}${REALDIR:+ VERIFY717_REAL_AGENT_DIR=${(q)REALDIR}}"; }
# A next command that runs this script again carries the current VERIFY717_* values.
next() { local c=$*; [[ -n $SBP && $c == "zsh $THIS "* ]] && c="$(envs) $c"; print -- "\n==> next (paste as is): $c"; }
ck() { if [[ $1 == 0 ]]; then print -r -- "CHECK $TASK $2: PASS${3:+ ($3)}"; else print -r -- "CHECK $TASK $2: FAIL${3:+ ($3)}"; OK=0; fi; }
verdict() {
  if (( OK )); then print -- "\nVERDICT $TASK $1: PASS"; next "$2"; return 0; fi
  print -- "\nVERDICT $TASK $1: FAIL (see the FAIL lines)"; next "$3"; return 1
}
# helper lines "PASS ..." / "FAIL ..." become CHECK lines and "FACT ..." FACT lines; others are shown as they are.
checks() { local label=$1 line; while IFS= read -r line; do
  case $line in PASS\ *) ck 0 "$label ${line#PASS }";; FAIL\ *) ck 1 "$label ${line#FAIL }";;
    FACT\ *) print -r -- "FACT $TASK ${line#FACT }";; *) print -r -- "  $line";; esac; done; }
# hc <label> <helper args...>: the helper's lines as checks; a non-zero helper exit (a crash included) is a FAIL too.
hc() { local label=$1 r; shift; helper "$@" 2>&1 | san | checks $label; r=${pipestatus[1]}; (( r == 0 )) || ck 1 "$label helper exited $r"; }
ours() { [[ ! -e $1 || -f $1/$MARK ]]; }
mark() { mkdir -p $1 && print -r -- "made by scripts/verify-717/steps.zsh at $(date '+%Y-%m-%dT%H:%M:%S%z')" > $1/$MARK; }
need() { local d; for d in "$@"; do [[ -f $d/$MARK ]] || { print -r -- "STOP: $(print -r -- $d | san) missing; run preflight first"; exit 1; }; done; }
needsb() {
  if [[ -z $SBP || -z $SBX ]]; then
    print -r -- "STOP: VERIFY717_SANDBOX_PYTHON and VERIFY717_SANDBOX_PATH must name the python with agent_sandbox and a PATH holding srt and node:"
    print -r -- "==> next (fill in both): VERIFY717_SANDBOX_PYTHON=<python with agent_sandbox> VERIFY717_SANDBOX_PATH=<PATH with srt and node> zsh $THIS $STEP"; exit 1
  fi
}
leftovers() { /usr/bin/pgrep -fl "graphtraj-717-|tmp/717/home-pi" 2>/dev/null | grep -v -e pgrep -e "steps.zsh" || true; }
remove() { chmod -R u+w $1 2>/dev/null; rm -rf $1; }
# The npm package directory of the pi on the clean PATH (its resolved entry's @scope/pkg ancestor).
pi_package() { clean $PY -I -c 'import shutil, sys
from pathlib import Path
entry = Path(shutil.which("pi")).resolve()
print(next(p for p in entry.parents if p.parent.parent.name == "node_modules" and p.parent.name.startswith("@")))'; }

case $STEP in
preflight)
  say "preflight (Main). Dialog: none. Network: none. Creates only the marked $(print -r -- $P $PI1 $PI2 | san), $(print -r -- $HOMEPI $ROOT | san)."
  needsb
  print -r -- "Worktree $(print -r -- $WT | san) | knobs: ${VERIFY717_H:+H }${VERIFY717_RT:+RT }${VERIFY717_TMP:+TMP }${VERIFY717_ROOT:+ROOT }${VERIFY717_HOMEPI:+HOMEPI }(none means Main's run)"
  [[ ${${TMPDIR:-/tmp}:A}/ != ${H:A}/* ]]; ck $? preflight-tmpdir "TMPDIR outside the Harness"
  v=$(clean $PY -I -c 'import importlib.metadata as m; print(m.version("graphtraj"), m.version("graftling"))' 2>&1); [[ $v == "$PNEW $GNEW" ]]; ck $? preflight-rt "RT graphtraj | graftling = $v (scripts/adopt-717 I done)"
  v=$(bounded 30 pi --version 2>&1 | tail -1); [[ $v == $WANT_PI ]]; ck $? preflight-pi "pi --version on the clean PATH: $v ($(clean /bin/sh -c 'command -v pi' | san))"
  v=$(clean PATH=$SBX /bin/sh -c 'command -v srt' 2>&1); [[ -n $v ]]; ck $? preflight-srt "srt on VERIFY717_SANDBOX_PATH: $(print -r -- ${v:-not found} | san)"
  [[ -n $v ]] && print -r -- "FACT $TASK srt version: $(bounded 30 env PATH=$SBX srt --version 2>&1 | head -1)"
  v=$(clean PATH=$SBX /bin/sh -c 'command -v node' 2>&1); [[ -n $v ]]; ck $? preflight-node "node on VERIFY717_SANDBOX_PATH: $(print -r -- ${v:-not found} | san)"
  bounded 30 env PATH=$SBX $SBP -c 'from agent_sandbox import wrap_command, is_sandbox_available, resolve_profile' 2>&1 | tail -2; ck $? preflight-sandbox-python "VERIFY717_SANDBOX_PYTHON imports agent_sandbox"
  [[ ${HOMEPI:A} == ${HOME:A}/* ]]; ck $? preflight-home "the Home-installed Pi copy $(print -r -- $HOMEPI | san) lies under the Home"
  for d in $ROOT $P $PI1 $PI2 $HOMEPI; do ours $d; ck $? preflight-target "$(print -r -- $d | san) $([[ -e $d ]] && print 'exists, made by this script' || print absent)"; done
  (( OK )) || { verdict preflight "" "fix the FAIL lines; nothing was created"; exit 1; }
  for d in $ROOT $P $PI1 $PI2 $HOMEPI; do remove $d; done
  mark $ROOT; mark $PI1; mark $PI2; mark $P
  helper prepare $P $GT $PI1/item3-agent $SBP $SBX 2>&1 | san | sed 's/^/  /'; r=${pipestatus[1]}
  ck $r preflight-repo "${P:t}: single repository, committed .graphtraj/config.yml and roles.yml (Pi role on nologin717/model-717 with the isolated agent dir ${PI1:t}/item3-agent), graphtraj setup, Task 1 ready"
  # The Pi package of this machine copied under the Home, with its own bin/pi link (item 2).
  PKG=$(pi_package 2>&1); [[ -d $PKG ]]; ck $? preflight-pi-package "pi package $(print -r -- $PKG | san)"
  if [[ -d $PKG ]]; then
    mark $HOMEPI; D=$HOMEPI/lib/node_modules/${PKG:h:t}; mkdir -p $D $HOMEPI/bin
    cp -R $PKG $D/ && ln -s ../lib/node_modules/${PKG:h:t}/${PKG:t}/$(clean $PY -I -c 'import json, sys; b = json.load(open(sys.argv[1]))["bin"]; print(b if isinstance(b, str) else b.get("pi") or next(iter(b.values())))' $PKG/package.json) $HOMEPI/bin/pi
    v=$(bounded 60 $HOMEPI/bin/pi --version 2>&1 | tail -1); [[ $v == $WANT_PI ]]; ck $? preflight-home-pi "$(print -r -- $HOMEPI/bin/pi | san) -> $(readlink $HOMEPI/bin/pi) runs: $v"
  fi
  verdict preflight "zsh $THIS item1" "report this output to the team; then: zsh $THIS cleanup" ;;

item1)
  say "item1 (Main). Dialog: none. Network: loopback only (mock provider in the helper). Bound: 2400 s. #655 item 1: native stored login (no api_key_env, no base_url): a real pi $WANT_PI child under real srt completes its first prompt, then send and resume; the projected <native>/agent/auth.json is private (0600, only the selected provider) during each execution and gone after it; pi-policy.json never grants the source auth.json; no auth.json.lock EPERM."
  needsb; need $PI1 $ROOT; E=$ROOT/item1; mkdir -p $E
  hc item1 pirun item1 $PI1 $E $SBP $SBX '' first,send,resume '' '' $LB
  print -r -- "  evidence: $(print -r -- $E | san)"
  v=$(leftovers); [[ -z $v ]]; ck $? item1-processes "no process of item1 left${v:+: $(print -r -- $v | tr '\n' ';' | cut -c1-200 | san)}"
  verdict item1 "zsh $THIS item2" "report this output and $(print -r -- $E | san) to the team; then: zsh $THIS cleanup" ;;

item2)
  say "item2 (Main). Dialog: none. Network: loopback only. Bound: 2400 s. #655 item 2: the pi $WANT_PI package copied under the Home ($(print -r -- $HOMEPI | san)) starts under the real srt locked profile: no MODULE_NOT_FOUND; allowRead grants the package and never the Home, an ancestor of it, or ~/.local / ~/.config umbrella directories."
  needsb; need $PI2 $ROOT $HOMEPI; E=$ROOT/item2; mkdir -p $E
  hc item2 pirun item2 $PI2 $E $SBP $SBX $HOMEPI/bin/pi home '' '' $LB
  print -r -- "  evidence: $(print -r -- $E | san)"
  v=$(leftovers); [[ -z $v ]]; ck $? item2-processes "no process of item2 left${v:+: $(print -r -- $v | tr '\n' ';' | cut -c1-200 | san)}"
  verdict item2 "zsh $THIS item3" "report this output and $(print -r -- $E | san) to the team; then: zsh $THIS cleanup" ;;

item3)
  say "item3 (Main). Dialog: none. Network: none. #655 item 3: graphtraj delivery --swarm-input for a Pi role whose provider/model the host Pi does not list (no stored login) names that provider/model and points to the stored Pi login and the API key variable."
  needsb; need $P $ROOT; E=$ROOT/item3; mkdir -p $E
  hc item3 item3 $P $GT $E
  verdict item3 "zsh $THIS item4" "report this output and $(print -r -- $E | san) to the team; then: zsh $THIS cleanup" ;;

item4)
  say "item4 (Main). Dialog: none. Network: none. Derived-Worktree CLI root: in ${P:t}'s dev, a Task Worktree and <task-worktree>/src, outside any Agent Session, graphtraj task graph, worldline read, doctor and runtimes answer for <repo> and read its real graph."
  need $P $ROOT; E=$ROOT/item4; mkdir -p $E
  hc item4 item4 $P $GT $E
  next_step=cleanup; [[ -n $REAL ]] && next_step=item1-real
  verdict item4 "zsh $THIS $next_step" "report this output and $(print -r -- $E | san) to the team; then: zsh $THIS cleanup" ;;

item1-real)
  say "item1-real (Main, optional). Dialog: none. Network: the real provider (a few tokens). Item 1 once more with VERIFY717_REAL_MODEL from the native stored login in VERIFY717_REAL_AGENT_DIR (read outside the sandbox, never written; only key names are printed)."
  needsb; need $PI1 $ROOT
  [[ -n $REAL ]] || { print -r -- "STOP: VERIFY717_REAL_MODEL is unset (optional step)"; print -- "\n==> next (paste as is): $(envs) VERIFY717_REAL_MODEL=<provider>/<model> zsh $THIS item1-real    (or skip it: zsh $THIS cleanup)"; exit 1; }
  RD=${REALDIR:-$(clean $PY -I -c 'import os; from pathlib import Path; print(os.environ.get("PI_CODING_AGENT_DIR") or Path.home() / ".pi/agent")')}
  E=$ROOT/item1-real; B=$PI1/real; mkdir -p $E $B
  hc item1-real pirun real $B $E $SBP $SBX '' real,send $REAL $RD 0
  verdict item1-real "zsh $THIS cleanup" "report this output and $(print -r -- $E | san) to the team; then: zsh $THIS cleanup" ;;

cleanup)
  say "cleanup (Main). Dialog: none. Stops leftover processes this script started (named by a graphtraj-717 path), removes the marked directories, <Harness>/tmp/717/verify and the rest of <Harness>/tmp/717 except backup/."
  for i in {1..20}; do [[ -z $(leftovers) ]] && break; sleep 1; done
  v=$(leftovers)
  if [[ -n $v ]]; then /usr/bin/pkill -f "graphtraj-717-|tmp/717/home-pi" 2>/dev/null; sleep 2; v=$(leftovers); fi
  [[ -z $v ]]; ck $? cleanup-processes "no process names a graphtraj-717 path${v:+: $(print -r -- $v | tr '\n' ';' | cut -c1-300 | san)}"
  for d in $P $PI1 $PI2 $HOMEPI $ROOT; do if [[ -f $d/$MARK ]]; then remove $d; [[ ! -e $d ]]; ck $? cleanup "$(print -r -- $d | san) removed"; else print -r -- "  $(print -r -- $d | san): no mark or absent, left alone"; fi; done
  for d in $TMPP/graphtraj-717-*(N/); do print -r -- "  $d: still present (no verify-717 mark), left alone"; done
  S=${ROOT:h}
  if [[ $S == */tmp/717 && -d $S ]]; then
    for d in $S/*(N) $S/.*(N); do [[ ${d:t} == (backup|raw|wheels) ]] && continue; remove $d; ck $? cleanup "$(print -r -- $d | san) removed"; done
    left=($S/*(N) $S/.*(N)); print -r -- "  <Harness>/tmp/717 holds: ${${left:t}:-nothing} (raw and wheels go with scripts/adopt-717 C)"
  fi
  older=($H/tmp/*/backup(N/)); print -r -- "FACT $TASK backups kept: $(print -r -- $older | san)"
  verdict cleanup "zsh $WT/scripts/adopt-717/steps.zsh C    (after acceptance; rollback stays available: zsh ${ROOT:h}/backup/tools/steps.zsh R)" "report this output to the team" ;;

*) print -r -- "usage: zsh $THIS preflight|item1|item2|item3|item4|item1-real|cleanup"; exit 2 ;;
esac
