#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 728 scope 3: real-host checks of graphtraj 0.15.2 | graftling 0.14.4 as installed in <Harness>/.venv-runtime (RT,
# upgraded by scripts/adopt-728) with this machine's real dsh 0.3.x, pi >= 1.9 + srt, agy, gh, and Antigravity Host/Hook.
# Spec: docs/specs/dsh-0-3-main-mcp-env-checkpoint-and-pi-custom-login-v0-15-2.md.
# Nothing here writes ~/.pi, ~/.dsh, ~/.graphtraj, ~/.claude.json, Conda or system Python; the Harness is not used as a
# project (item6 reads <Harness>/.agents/plugins/graphtraj/mcp_config.json only). Directories: /tmp/graphtraj-728-dsh,
# /tmp/graphtraj-728-pi, /tmp/graphtraj-728-ag, and evidence in <Harness>/tmp/728/verify; all marked.
# Run one step at a time:  zsh <this file> <step>
#   preflight -> item1 -> item2 -> item3 -> item4 -> item5 -> item6 -> [item2-real] -> cleanup
#   (then: zsh scripts/adopt-728/steps.zsh C)
# Every step waits for all its work, prints CHECK/FACT lines, a VERDICT and LAST a ready-to-paste next command.
# Dialog: none in every step.
# Required from Main's environment for preflight, item1 and item2 (no path is written in these files):
#   VERIFY728_SANDBOX_PYTHON  a python that imports agent_sandbox (Pi child launch.py runs in it)
#   VERIFY728_SANDBOX_PATH    a PATH that holds srt and node (Pi child sandbox_path)
# Optional for item5:
#   VERIFY728_AGY_MODEL       optional model id for real agy acp (omit to use agy's logged-in default)
# Optional for item2-real (all parameterized; zero literals in repo):
#   VERIFY728_REAL_MODEL=<provider>/<model>  VERIFY728_REAL_BASE_URL=<url>  VERIFY728_REAL_API=<api>
#   VERIFY728_REAL_AGENT_DIR (default: native Pi agent dir)  VERIFY728_REAL_API_KEY_ENV (optional)
# Optional: VERIFY728_PI_LOCAL_BINDING=0 to drop pi.allow_local_binding for mock Pi runs (default 1).
# Rehearsal knobs (Engineer only; Main leaves them unset):
#   VERIFY728_H VERIFY728_RT VERIFY728_TMP VERIFY728_ROOT VERIFY728_SKIP_LIVE_AGY
emulate -L zsh
setopt pipe_fail no_unset extended_glob
TASK=728 PNEW=0.15.2 GNEW=0.14.4
THIS=${0:A} SD=${0:A:h}
WT=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel 2>/dev/null)
H=${VERIFY728_H:-${WT:h:h:h:h}}
RT=${VERIFY728_RT:-$H/.venv-runtime}; PY=$RT/bin/python GT=$RT/bin/graphtraj
TMPP=${VERIFY728_TMP:-/tmp}
ROOT=${VERIFY728_ROOT:-$H/tmp/728/verify}
DSHD=$TMPP/graphtraj-728-dsh PID=$TMPP/graphtraj-728-pi AGD=$TMPP/graphtraj-728-ag
MARK=.made-by-verify-728
SBP=${VERIFY728_SANDBOX_PYTHON:-} SBX=${VERIFY728_SANDBOX_PATH:-}
AGY_MODEL=${VERIFY728_AGY_MODEL:-}
SKIP_LIVE_AGY=${VERIFY728_SKIP_LIVE_AGY:-0}
REAL_MODEL=${VERIFY728_REAL_MODEL:-} REAL_URL=${VERIFY728_REAL_BASE_URL:-}
REAL_API=${VERIFY728_REAL_API:-} REAL_DIR=${VERIFY728_REAL_AGENT_DIR:-}
REAL_KEY_ENV=${VERIFY728_REAL_API_KEY_ENV:-}
LB=${VERIFY728_PI_LOCAL_BINDING:-1}
STEP=${1:-}
path=($HOME/.local/bin /opt/homebrew/bin /usr/local/bin $path)
OK=1
clean() { env -i HOME=$HOME USER=${USER:-} PATH=${(j.:.)path} TERM=${TERM:-xterm} TMPDIR=${TMPDIR:-/tmp} LANG=${LANG:-en_US.UTF-8} "$@"; }
# Preserve an optional named API key env var only for item2-real when explicitly requested.
clean_with_real_key() {
  if [[ -n $REAL_KEY_ENV && -n ${(P)REAL_KEY_ENV:-} ]]; then
    clean "$REAL_KEY_ENV=${(P)REAL_KEY_ENV}" "$@"
  else
    clean "$@"
  fi
}
bounded() { local s=$1; shift; clean /usr/bin/perl -e 'alarm shift; exec @ARGV or die "cannot run $ARGV[0]: $!\n"' $s "$@"; }
bounded_real() { local s=$1; shift; clean_with_real_key /usr/bin/perl -e 'alarm shift; exec @ARGV or die "cannot run $ARGV[0]: $!\n"' $s "$@"; }
helper() { bounded 2400 $PY -I $SD/v728.py "$@"; }
helper_real() { bounded_real 2400 $PY -I $SD/v728.py "$@"; }
san() { sed "s#${H:A}#<Harness>#g; s#$H#<Harness>#g; s#${TMPP:A}/graphtraj-728#<TMP>/graphtraj-728#g; s#$TMPP/graphtraj-728#<TMP>/graphtraj-728#g; s#$HOME#<HOME>#g"; }
say() { print -- "\n### $*"; }
envs() {
  print -r -- "VERIFY728_SANDBOX_PYTHON=${(q)SBP} VERIFY728_SANDBOX_PATH=${(q)SBX}${AGY_MODEL:+ VERIFY728_AGY_MODEL=${(q)AGY_MODEL}}${REAL_MODEL:+ VERIFY728_REAL_MODEL=${(q)REAL_MODEL}}${REAL_URL:+ VERIFY728_REAL_BASE_URL=${(q)REAL_URL}}${REAL_API:+ VERIFY728_REAL_API=${(q)REAL_API}}${REAL_DIR:+ VERIFY728_REAL_AGENT_DIR=${(q)REAL_DIR}}${REAL_KEY_ENV:+ VERIFY728_REAL_API_KEY_ENV=${(q)REAL_KEY_ENV}}"
}
next() { local c=$*; [[ -n $SBP && $c == "zsh $THIS "* ]] && c="$(envs) $c"; print -- "\n==> next (paste as is): $c"; }
ck() { if [[ $1 == 0 ]]; then print -r -- "CHECK $TASK $2: PASS${3:+ ($3)}"; else print -r -- "CHECK $TASK $2: FAIL${3:+ ($3)}"; OK=0; fi; }
verdict() {
  if (( OK )); then print -- "\nVERDICT $TASK $1: PASS"; next "$2"; return 0; fi
  print -- "\nVERDICT $TASK $1: FAIL (see the FAIL lines)"; next "$3"; return 1
}
checks() { local label=$1 line; while IFS= read -r line; do
  case $line in PASS\ *) ck 0 "$label ${line#PASS }";; FAIL\ *) ck 1 "$label ${line#FAIL }";;
    FACT\ *) print -r -- "FACT $TASK ${line#FACT }";; *) print -r -- "  $line";; esac; done; }
hc() { local label=$1 r; shift; helper "$@" 2>&1 | san | checks $label; r=${pipestatus[1]}; (( r == 0 )) || ck 1 "$label helper exited $r"; }
hc_real() { local label=$1 r; shift; helper_real "$@" 2>&1 | san | checks $label; r=${pipestatus[1]}; (( r == 0 )) || ck 1 "$label helper exited $r"; }
ours() { [[ ! -e $1 || -f $1/$MARK ]]; }
mark() { mkdir -p $1 && print -r -- "made by scripts/verify-728/steps.zsh at $(date '+%Y-%m-%dT%H:%M:%S%z')" > $1/$MARK; }
need() { local d; for d in "$@"; do [[ -f $d/$MARK ]] || { print -r -- "STOP: $(print -r -- $d | san) missing; run preflight first"; exit 1; }; done; }
needsb() {
  if [[ -z $SBP || -z $SBX ]]; then
    print -r -- "STOP: VERIFY728_SANDBOX_PYTHON and VERIFY728_SANDBOX_PATH must name the python with agent_sandbox and a PATH holding srt and node:"
    print -r -- "==> next (fill in both): VERIFY728_SANDBOX_PYTHON=<python with agent_sandbox> VERIFY728_SANDBOX_PATH=<PATH with srt and node> zsh $THIS $STEP"; exit 1
  fi
}
leftovers() { /usr/bin/pgrep -fl "graphtraj-728-" 2>/dev/null | grep -v -e pgrep -e "steps.zsh" || true; }
remove() { chmod -R u+w $1 2>/dev/null; rm -rf $1; }

case $STEP in
preflight)
  say "preflight (Main). Dialog: none. Network: none. Creates only the marked $(print -r -- $DSHD $PID $AGD $ROOT | san)."
  needsb
  print -r -- "Worktree $(print -r -- $WT | san) | knobs: ${VERIFY728_H:+H }${VERIFY728_RT:+RT }${VERIFY728_TMP:+TMP }${VERIFY728_ROOT:+ROOT }${VERIFY728_SKIP_LIVE_AGY:+SKIP_LIVE_AGY }(none means Main's run)"
  [[ ${${TMPDIR:-/tmp}:A}/ != ${H:A}/* ]]; ck $? preflight-tmpdir "TMPDIR outside the Harness"
  v=$(clean $PY -I -c 'import importlib.metadata as m; print(m.version("graphtraj"), m.version("graftling"))' 2>&1); [[ $v == "$PNEW $GNEW" ]]; ck $? preflight-rt "RT graphtraj | graftling = $v (scripts/adopt-728 I done)"
  v=$(bounded 30 dsh --version 2>&1 | tail -1); [[ $v == 0.3.* ]]; ck $? preflight-dsh "dsh --version on clean PATH is 0.3.x: $v ($(clean /bin/sh -c 'command -v dsh' | san))"
  print -r -- "FACT $TASK dsh version: $v"
  v=$(bounded 30 pi --version 2>&1 | tail -1)
  clean $PY -I -c 'import re, sys; m = re.match(r"^(\d+)\.(\d+)", sys.argv[1]); sys.exit(0 if m and (int(m[1]), int(m[2])) >= (1, 9) else 1)' "$v"
  ck $? preflight-pi "pi --version on clean PATH is >= 1.9: $v ($(clean /bin/sh -c 'command -v pi' | san))"
  print -r -- "FACT $TASK pi version: $v"
  v=$(clean PATH=$SBX /bin/sh -c 'command -v srt' 2>&1); [[ -n $v ]]; ck $? preflight-srt "srt on VERIFY728_SANDBOX_PATH: $(print -r -- ${v:-not found} | san)"
  [[ -n $v ]] && print -r -- "FACT $TASK srt version: $(bounded 30 env PATH=$SBX srt --version 2>&1 | head -1)"
  v=$(clean PATH=$SBX /bin/sh -c 'command -v node' 2>&1); [[ -n $v ]]; ck $? preflight-node "node on VERIFY728_SANDBOX_PATH: $(print -r -- ${v:-not found} | san)"
  [[ -n $v ]] && print -r -- "FACT $TASK node version: $(bounded 30 env PATH=$SBX node --version 2>&1 | head -1)"
  v=$(clean /bin/sh -c 'command -v agy' 2>&1); [[ -n $v ]]; ck $? preflight-agy "agy on clean PATH: $(print -r -- ${v:-not found} | san)"
  [[ -n $v ]] && print -r -- "FACT $TASK agy version: $(bounded 30 agy --version 2>&1 | head -1)"
  v=$(clean /bin/sh -c 'command -v gh' 2>&1); [[ -n $v ]]; ck $? preflight-gh "gh on clean PATH: $(print -r -- ${v:-not found} | san)"
  [[ -n $v ]] && print -r -- "FACT $TASK gh version: $(bounded 30 gh --version 2>&1 | head -1)"
  bounded 30 env PATH=$SBX $SBP -c 'from agent_sandbox import wrap_command, is_sandbox_available, resolve_profile' 2>&1 | tail -2; ck $? preflight-sandbox-python "VERIFY728_SANDBOX_PYTHON imports agent_sandbox"
  for d in $ROOT $DSHD $PID $AGD; do ours $d; ck $? preflight-target "$(print -r -- $d | san) $([[ -e $d ]] && print 'exists, made by this script' || print absent)"; done
  (( OK )) || { verdict preflight "" "fix the FAIL lines; nothing was created"; exit 1; }
  for d in $ROOT $DSHD $PID $AGD; do remove $d; done
  mark $ROOT; mark $DSHD; mark $PID; mark $AGD
  verdict preflight "zsh $THIS item1" "report this output to the team; then: zsh $THIS cleanup" ;;

item1)
  say "item1 (Main). Dialog: none. Network: loopback only. Bound: 2400 s. #659 Bug 1: real DSH 0.3.x Main (main_entry patch + @deepseek-ai/dsh-subprocess scrubbedParentEnv + @deepseek-ai/dsh-mcp-client) starts graphtraj.interfaces.mcp, reads host-exported api_key_env, dispatches a real Pi Worker successfully, and confirms undeclared secrets and stale DSH_* keys do not leak into the Worker subprocess."
  needsb; need $DSHD $ROOT; E=$ROOT/item1; mkdir -p $E
  hc item1 item1 $DSHD $E $PY $GT $SBP $SBX $LB
  print -r -- "  evidence: $(print -r -- $E | san)"
  v=$(leftovers); [[ -z $v ]]; ck $? item1-processes "no process of item1 left${v:+: $(print -r -- $v | tr '\n' ';' | cut -c1-200 | san)}"
  verdict item1 "zsh $THIS item2" "report this output and $(print -r -- $E | san) to the team; then: zsh $THIS cleanup" ;;

item2)
  say "item2 (Main). Dialog: none. Network: loopback only. Bound: 2400 s. #659 Bug 2 (Scheme A + C): real pi + srt with base_url + api: (a) without api_key_env preserves real provider, projects single-provider 0600 auth.json without apiKey='local', authenticates first turn, discards auth.json & .lock on exit, keeps host auth.json denied & unchanged; (b) with api_key_env gives env var precedence over stored login; (c) unknown/extension provider without base_url returns actionable secret-free ROLE_CONFIG_UNSUPPORTED."
  needsb; need $PID $ROOT; E=$ROOT/item2; mkdir -p $E
  hc item2 item2 $PID $E $GT $SBP $SBX $LB
  print -r -- "  evidence: $(print -r -- $E | san)"
  v=$(leftovers); [[ -z $v ]]; ck $? item2-processes "no process of item2 left${v:+: $(print -r -- $v | tr '\n' ';' | cut -c1-200 | san)}"
  verdict item2 "zsh $THIS item3" "report this output and $(print -r -- $E | san) to the team; then: zsh $THIS cleanup" ;;

item3)
  say "item3 (Main). Dialog: none. Network: none. Bound: 2400 s. #660: real installed DSH 0.3.x packages (@deepseek-ai/dsh-session-checkpoint-policy, @deepseek-ai/dsh-session*) + installed tool.mjs and collection.mjs: entry() failure diagnostics & AbortError cancellation; simulated session/collect failure under session-checkpoint-policy logs diagnostics and does not block mcp__graphtraj__tasks; incremental suffix draining and Worker flush barrier."
  need $DSHD $ROOT; E=$ROOT/item3; mkdir -p $E
  hc item3 item3 $DSHD $E $PY
  print -r -- "  evidence: $(print -r -- $E | san)"
  v=$(leftovers); [[ -z $v ]]; ck $? item3-processes "no process of item3 left${v:+: $(print -r -- $v | tr '\n' ';' | cut -c1-200 | san)}"
  verdict item3 "zsh $THIS item4" "report this output and $(print -r -- $E | san) to the team; then: zsh $THIS cleanup" ;;

item4)
  say "item4 (Main). Dialog: none. Network: none. Bound: 2400 s. Antigravity Remote Control PreToolUse force_ask approval: real installed graphtraj.runtimes.antigravity.host serve + graftling.antigravity.hook (SessionStart, PreToolUse, PostToolUse, Stop) + MCP stdio client: hooks.json timeout=60, force_ask with reason (inline & arguments_file), allow for non-reviewed, single-use tools/call without elicitation/create, deny/PostToolUse/Stop non-replay, arguments_file tamper & state drift fail-closed."
  need $AGD $ROOT; E=$ROOT/item4; mkdir -p $E
  hc item4 item4 $AGD $E $PY
  print -r -- "  evidence: $(print -r -- $E | san)"
  v=$(leftovers); [[ -z $v ]]; ck $? item4-processes "no process of item4 left${v:+: $(print -r -- $v | tr '\n' ';' | cut -c1-200 | san)}"
  verdict item4 "zsh $THIS item5" "report this output and $(print -r -- $E | san) to the team; then: zsh $THIS cleanup" ;;

item5)
  say "item5 (Main). Dialog: none. Network: $([[ $SKIP_LIVE_AGY == 1 ]] && print 'none (rehearsal VERIFY728_SKIP_LIVE_AGY=1)' || print 'real agy acp + local ACP'). Bound: 2400 s. Antigravity subagent mode='auto' own controlled host MCP local auto-allow: (a) real agy acp session calls its own injected graphtraj MCP server (tasks/subagents) with zero pending permissions and zero parent_notice; (b) deterministic ACP JSON-RPC subprocess against installed AntigravityManagedExecution verifies own graphtraj auto-allow vs external MCP, unknown tool, BypassSandbox=True, and non-auto mode escalation."
  need $AGD $ROOT; E=$ROOT/item5; mkdir -p $E
  hc item5 item5 $AGD $E $PY $GT "$AGY_MODEL" "$SKIP_LIVE_AGY"
  print -r -- "  evidence: $(print -r -- $E | san)"
  v=$(leftovers); [[ -z $v ]]; ck $? item5-processes "no process of item5 left${v:+: $(print -r -- $v | tr '\n' ';' | cut -c1-200 | san)}"
  verdict item5 "zsh $THIS item6" "report this output and $(print -r -- $E | san) to the team; then: zsh $THIS cleanup" ;;

item6)
  say "item6 (Main). Dialog: none. Network: none. Bound: 2400 s. Antigravity Main PATH/gh normalization & task_integrate controlled dev push: target mcp_config.json env.PATH normalized; under stripped PATH=/usr/bin:/bin, antigravity.host serve normalizes PATH at startup and github_backup.gh_api resolves & invokes real gh; isolated project + local bare origin proves real CLI graphtraj task integrate --push-remote origin fast-forwards refs/heads/dev (push.outcome='pushed'), rejects invalid push options/unknown remotes, and preserves local task-integrated on non-fast-forward failure (push.outcome='failed')."
  need $AGD $ROOT; E=$ROOT/item6; mkdir -p $E
  hc item6 item6 $AGD $E $H $PY $GT
  print -r -- "  evidence: $(print -r -- $E | san)"
  v=$(leftovers); [[ -z $v ]]; ck $? item6-processes "no process of item6 left${v:+: $(print -r -- $v | tr '\n' ';' | cut -c1-200 | san)}"
  next_step=cleanup; [[ -n $REAL_MODEL && -n $REAL_URL && -n $REAL_API ]] && next_step=item2-real
  verdict item6 "zsh $THIS $next_step" "report this output and $(print -r -- $E | san) to the team; then: zsh $THIS cleanup" ;;

item2-real)
  say "item2-real (Main, optional). Dialog: none. Network: configured real endpoint (a few tokens). Runs one real Pi + srt turn against VERIFY728_REAL_MODEL / VERIFY728_REAL_BASE_URL / VERIFY728_REAL_API using stored login or VERIFY728_REAL_API_KEY_ENV (zero literals in repo; only key names printed)."
  needsb; need $PID $ROOT
  if [[ -z $REAL_MODEL || -z $REAL_URL || -z $REAL_API ]]; then
    print -r -- "STOP: set VERIFY728_REAL_MODEL=<provider>/<model>, VERIFY728_REAL_BASE_URL=<url>, VERIFY728_REAL_API=<api> (optional step)"
    print -- "\n==> next (paste as is): $(envs) VERIFY728_REAL_MODEL=<provider>/<model> VERIFY728_REAL_BASE_URL=<url> VERIFY728_REAL_API=<api> zsh $THIS item2-real    (or skip it: zsh $THIS cleanup)"
    exit 1
  fi
  RD=${REAL_DIR:-$(clean $PY -I -c 'import os; from pathlib import Path; print(os.environ.get("PI_CODING_AGENT_DIR") or Path.home() / ".pi/agent")')}
  E=$ROOT/item2-real; B=$PID/real; mkdir -p $E $B
  hc_real item2-real item2_real $B $E $SBP $SBX $REAL_MODEL $REAL_URL $REAL_API $RD "$REAL_KEY_ENV"
  verdict item2-real "zsh $THIS cleanup" "report this output and $(print -r -- $E | san) to the team; then: zsh $THIS cleanup" ;;

cleanup)
  say "cleanup (Main). Dialog: none. Stops leftover processes named by graphtraj-728, removes marked directories and <Harness>/tmp/728/verify, leaving every tmp/*/backup untouched."
  for i in {1..20}; do [[ -z $(leftovers) ]] && break; sleep 1; done
  v=$(leftovers)
  if [[ -n $v ]]; then /usr/bin/pkill -f "graphtraj-728-" 2>/dev/null; sleep 2; v=$(leftovers); fi
  [[ -z $v ]]; ck $? cleanup-processes "no process names a graphtraj-728 path${v:+: $(print -r -- $v | tr '\n' ';' | cut -c1-300 | san)}"
  for d in $DSHD $PID $AGD $ROOT; do
    if [[ -f $d/$MARK ]]; then remove $d; [[ ! -e $d ]]; ck $? cleanup "$(print -r -- $d | san) removed"
    else print -r -- "  $(print -r -- $d | san): no mark or absent, left alone"; fi
  done
  for d in $TMPP/graphtraj-728-*(N/); do print -r -- "  $d: still present (no verify-728 mark), left alone"; done
  S=${ROOT:h}
  if [[ $S == */tmp/728 && -d $S ]]; then
    for d in $S/*(N) $S/.*(N); do [[ ${d:t} == (backup|raw|wheels) ]] && continue; remove $d; ck $? cleanup "$(print -r -- $d | san) removed"; done
    left=($S/*(N) $S/.*(N)); print -r -- "  <Harness>/tmp/728 holds: ${${left:t}:-nothing} (raw and wheels go with scripts/adopt-728 C)"
  fi
  older=($H/tmp/*/backup(N/)); print -r -- "FACT $TASK backups kept: $(print -r -- $older | san)"
  verdict cleanup "zsh $WT/scripts/adopt-728/steps.zsh C    (after acceptance; rollback stays available: zsh ${ROOT:h}/backup/tools/steps.zsh R)" "report this output to the team" ;;

*) print -r -- "usage: zsh $THIS preflight|item1|item2|item3|item4|item5|item6|item2-real|cleanup"; exit 2 ;;
esac
