#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 710 scope 3: real-host checks of graphtraj 0.15.0 | graftling 0.14.2 as installed in <Harness>/.venv-runtime (RT,
# upgraded by scripts/adopt-710) with the real Claude Code 2.1.340 of this machine. Specs:
# docs/specs/claude-worker-and-single-repo-layout-v0-14-2.md and docs/specs/task-dag-dependency-artifacts-v0-15-0.md.
# Nothing here writes ~/.claude.json, a trust store, a user setting, Conda or system Python; the Harness is not used as
# a project. Projects are /tmp/graphtraj-710-{single,gate,sha256,empty}, each a marked single repository whose
# .graphtraj/config.yml (default paths.docs .graphtraj/docs) and roles.yml are COMMITTED before `graphtraj setup`;
# evidence goes to <Harness>/tmp/710/verify (marked). Commands run in a clean environment (HOME USER PATH TERM TMPDIR
# LANG and the NAMES in VERIFY710_PASS_ENV, default none); the Claude Worker is launched by RT's graphtraj.
# The helper v710.py beside this file runs in RT's python (-I).
# Run one step at a time:  zsh <this file> <step>
#   preflight -> layout -> artifacts -> worker -> budget -> sha256 -> cleanup   (then: zsh scripts/adopt-710/steps.zsh C)
# Every step is bounded, waits for all its work, prints CHECK/FACT lines, a VERDICT and LAST a ready-to-paste next
# command. Dialog: none in every step (the Worker and the verified Main run headless; nothing is answered or edited).
# subagents send/resume/interrupt/retire come from a verified caller: a headless Claude Code Main (claude -p) in the
# isolated project, using the host material `graphtraj claude-host --project <P> --write` put there in preflight,
# loaded for that session only with --plugin-dir/--settings/--mcp-config --strict-mcp-config (as verify-704 live), and
# only mcp__graphtraj__subagents allowed. Only a live Worker is stopped. Where this host cannot produce a path honestly
# (the verified Main is refused, or the Worker cannot start an MCP server outside the project), the step prints
# "FACT 710 <label> BOUNDARY ..." with the reason instead of a CHECK, and the VERDICT says so.
# Required from Main's environment: VERIFY710_MODEL, the Claude model the Worker role runs (roles.yml requires a model
#   for a role without a connection; no model is written in this file). Every step but cleanup prints it as a FACT and
#   STOPs naming the variable when it is unset or not version-pinned as RT's graphtraj.runtimes.claude.adapter requires;
#   the printed next commands carry its current value.
# Rehearsal knobs (Engineer only; Main leaves them unset): VERIFY710_H VERIFY710_RT VERIFY710_TMP VERIFY710_ROOT
#   VERIFY710_NO_CLAUDE=1 (skip what needs the real claude CLI; those checks print SKIP and the verdict says so)
emulate -L zsh
setopt pipe_fail no_unset extended_glob
TASK=710 WANT_CLAUDE=2.1.340 PNEW=0.15.0 GNEW=0.14.2
THIS=${0:A} SD=${0:A:h}
WT=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel 2>/dev/null)
H=${VERIFY710_H:-${WT:h:h:h:h}}
RT=${VERIFY710_RT:-$H/.venv-runtime}; PY=$RT/bin/python GT=$RT/bin/graphtraj
TMPP=${VERIFY710_TMP:-/tmp}
ROOT=${VERIFY710_ROOT:-$H/tmp/710/verify}
P=$TMPP/graphtraj-710-single PG=$TMPP/graphtraj-710-gate PS=$TMPP/graphtraj-710-sha256 PE=$TMPP/graphtraj-710-empty
MARK=.made-by-verify-710
MODEL=${VERIFY710_MODEL:-}
STEP=${1:-}
if [[ $STEP != (cleanup|) ]]; then
  if [[ -z ${MODEL// /} ]]; then
    print -r -- "STOP: VERIFY710_MODEL is unset. Set it to the Claude model the Worker role should run, then rerun:"
    print -r -- "==> next (fill in the model): VERIFY710_MODEL=<model> zsh ${0:A} $STEP"; exit 1
  fi
  # The installed product's own rule for a role without a connection (a version-pinned claude-<family>-<version>).
  if ! env -i PATH=/usr/bin:/bin $PY -I -c 'import sys; from graphtraj.runtimes.claude.adapter import PINNED_MODEL; sys.exit(not PINNED_MODEL.fullmatch(sys.argv[1]))' "$MODEL" 2>/dev/null; then
    print -r -- "STOP: VERIFY710_MODEL=$MODEL is not a version-pinned claude-<family>-<version> model, which RT requires of a Claude role without a connection. Set it and rerun:"
    print -r -- "==> next (fill in the model): VERIFY710_MODEL=<model> zsh ${0:A} $STEP"; exit 1
  fi
  print -r -- "FACT 710 Worker role model (VERIFY710_MODEL from the environment): $MODEL"
fi
NOCLAUDE=${VERIFY710_NO_CLAUDE:-}
WAIT=900   # seconds a Worker may take to commit and submit
path=($HOME/.local/bin /opt/homebrew/bin /usr/local/bin $path)
OK=1 SKIPPED=0 BOUNDED=0
PASS_NAMES=(${=${VERIFY710_PASS_ENV:-}})
clean() { local n kv=(); for n in $PASS_NAMES; do [[ -n ${(P)n:-} ]] && kv+=("$n=${(P)n}"); done
          env -i HOME=$HOME USER=${USER:-} PATH=${(j.:.)path} TERM=${TERM:-xterm} TMPDIR=${TMPDIR:-/tmp} LANG=${LANG:-en_US.UTF-8} $kv "$@"; }
# bounded <seconds> <program> <args...>: perl runs the program in the clean environment under an alarm.
bounded() { local s=$1; shift; clean /usr/bin/perl -e 'alarm shift; exec @ARGV or die "cannot run $ARGV[0]: $!\n"' $s "$@"; }
helper() { bounded 1500 $PY -I $SD/v710.py "$@"; }
san() { sed "s#${H:A}#<Harness>#g; s#$H#<Harness>#g; s#${TMPP:A}/graphtraj-710#<TMP>/graphtraj-710#g; s#$TMPP/graphtraj-710#<TMP>/graphtraj-710#g; s#$HOME#<HOME>#g"; }
say() { print -- "\n### $*"; }
# A next command that runs this script again carries the current VERIFY710_MODEL.
next() { local c=$*; [[ -n $MODEL && $c == "zsh $THIS "* ]] && c="VERIFY710_MODEL=${(q)MODEL} $c"; print -- "\n==> next (paste as is): $c"; }
ck() { if [[ $1 == 0 ]]; then print -r -- "CHECK $TASK $2: PASS${3:+ ($3)}"; else print -r -- "CHECK $TASK $2: FAIL${3:+ ($3)}"; OK=0; fi; }
skip() { print -r -- "CHECK $TASK $1: SKIP (VERIFY710_NO_CLAUDE rehearsal; Main's run executes it)"; SKIPPED=1; }
verdict() {
  local notes="$( (( SKIPPED )) && print ' (with SKIP lines: rehearsal only)')$( (( BOUNDED )) && print ' (with BOUNDARY FACT lines: not shown on this host; report them)')"
  if (( OK )); then print -- "\nVERDICT $TASK $1: PASS$notes"; next "$2"; return 0; fi
  print -- "\nVERDICT $TASK $1: FAIL (see the FAIL lines)$notes"; next "$3"; return 1
}
# helper lines "PASS ..." / "FAIL ..." become CHECK lines and "BOUNDARY ..." a BOUNDARY FACT; others are shown as they are.
# checks runs in the current shell (the last element of a zsh pipeline), so OK and BOUNDED carry to the verdict.
checks() { local label=$1 line; while IFS= read -r line; do
  case $line in PASS\ *) ck 0 "$label ${line#PASS }";; FAIL\ *) ck 1 "$label ${line#FAIL }";;
    BOUNDARY\ *) print -r -- "FACT $TASK $label BOUNDARY: ${line#BOUNDARY }"; BOUNDED=1;; *) print -r -- "  $line";; esac; done; }
# hc <label> <helper args...>: the helper's lines as checks; a non-zero helper exit (a crash included) is a FAIL too.
hc() { local label=$1 r; shift; helper "$@" 2>&1 | san | checks $label; r=${pipestatus[1]}; (( r == 0 )) || ck 1 "$label helper exited $r"; }
# Isolated-project host material for the verified Main; kept out of the project's Git through its own .git/info/exclude.
HOSTFILES=(.mcp.json .claude/settings.local.json .claude/skills/graphtraj-claude-host/ .claude/skills/graphtraj/ .graphtraj/claude-host/)
# stopw <label> <project> <alias> <evidence>: stop the Worker only if it is live (interrupt then retire from the verified Main).
stopw() { [[ -n $3 ]] || { print -r -- "  $2: no Worker alias recorded; nothing to stop" | san; return; }; mkdir -p $4; hc $1 stop $2 $3 $4 ${NOCLAUDE:+no-}claude; }
ours() { [[ ! -e $1 || -f $1/$MARK ]]; }
mark() { mkdir -p $1 && print -r -- "made by scripts/verify-710/steps.zsh at $(date '+%Y-%m-%dT%H:%M:%S%z')" > $1/$MARK; }
need() { local d; for d in "$@"; do [[ -f $d/$MARK ]] || { print -r -- "STOP: $(print -r -- $d | san) missing; run preflight first"; exit 1; }; done; }
graph_states() { (cd $1 && clean $GT task graph --view full 2>&1) | clean $PY -I -c 'import sys, yaml; g = yaml.safe_load(sys.stdin) or {}; print(" ".join("%s:%s" % (t["task_id"], t.get("status")) for t in g.get("tasks") or []))'; }
alias_of() { [[ -f $ROOT/$1/alias ]] && print -r -- "$(<$ROOT/$1/alias)"; }
leftovers() { /usr/bin/pgrep -fl "graphtraj-710-" 2>/dev/null | grep -v -e pgrep -e "steps.zsh" || true; }

case $STEP in
preflight)
  say "preflight (Main). Dialog: none. Network: one short model reply (claude -p). Creates only the marked /tmp/graphtraj-710-* projects (with the verified Main's claude-host material in single and sha256) and <Harness>/tmp/710/verify."
  print -r -- "Worktree $(print -r -- $WT | san) | knobs: ${VERIFY710_H:+H }${VERIFY710_RT:+RT }${VERIFY710_TMP:+TMP }${VERIFY710_ROOT:+ROOT }${NOCLAUDE:+NO_CLAUDE }(none means Main's run)"
  [[ -n $ZSH_VERSION ]]; ck $? preflight-zsh "launched through zsh $ZSH_VERSION"
  [[ ${${TMPDIR:-/tmp}:A}/ != ${H:A}/* ]]; ck $? preflight-tmpdir "TMPDIR outside the Harness"
  v=$(clean $PY -I -c 'import importlib.metadata as m; print(m.version("graphtraj"), m.version("graftling"))' 2>&1); [[ $v == "$PNEW $GNEW" ]]; ck $? preflight-rt "RT graphtraj | graftling = $v (scripts/adopt-710 I done)"
  for d in $ROOT $P $PG $PS $PE; do ours $d; ck $? preflight-target "$(print -r -- $d | san) $([[ -e $d ]] && print 'exists, made by this script' || print absent)"; done
  (( OK )) || { verdict preflight "" "fix the FAIL lines; nothing was created"; exit 1; }
  rm -rf $ROOT $P $PG $PS $PE; mark $ROOT; mark $PE
  if [[ -n $NOCLAUDE ]]; then skip preflight-claude-version; skip preflight-claude-probe
  else
    C=$(whence -p claude 2>/dev/null); [[ -n $C ]]; ck $? preflight-claude-found "$(print -r -- ${C:-not on PATH} | san)"
    v=$(cd $PE && bounded 30 claude --version 2>&1 | head -1); [[ $v == *$WANT_CLAUDE* ]]; ck $? preflight-claude-version "$v"
    v=$(cd $PE && bounded 30 claude auth status 2>&1 | clean $PY -I -c 'import json, sys
t = sys.stdin.read()
try: d = json.loads(t); print("loggedIn", d.get("loggedIn"), "authMethod", d.get("authMethod"))
except ValueError: print("not JSON:", t.strip().splitlines()[0][:100] if t.strip() else "(empty)")')
    print -r -- "FACT $TASK claude auth status: $v"
    (cd $PE && bounded 120 claude -p "Reply with exactly one line: READY-710 and the model id you are running. Use no tool." < /dev/null > $ROOT/probe.txt 2>&1); r=$?
    grep -q READY-710 $ROOT/probe.txt; ck $? preflight-claude-probe "exit $r; $(grep -m1 READY-710 $ROOT/probe.txt || head -c 200 $ROOT/probe.txt | tr '\n' ' ' | san)"
  fi
  for d in $P $PG; do mark $d; helper prepare $d sha1 $MODEL $GT 2>&1 | san | sed 's/^/  /'; ck $? preflight-repo "${d:t}: SHA-1 single repository, committed config.yml and roles.yml, default paths.docs .graphtraj/docs, graphtraj setup"; done
  mark $PS; helper prepare $PS sha256 $MODEL $GT 2>&1 | san | sed 's/^/  /'; ck $? preflight-repo "${PS:t}: git init --object-format=sha256, committed config.yml and roles.yml, graphtraj setup"
  helper register-ready $P $GT 0 2>&1 | san | sed 's/^/  /'; ck $? preflight-probe-task "${P:t} Task 1 (correction_rounds 0) ready"
  helper register-ready $PS $GT 2 2>&1 | san | sed 's/^/  /'; ck $? preflight-probe-task "${PS:t} Task 1 (correction_rounds 2) ready"
  for d in $P $PS; do v=$(graph_states $d); [[ $v == "1:ready" ]]; ck $? preflight-probe-ready "${d:t} task graph: $v"; done
  # The verified Main's host material, written only inside the isolated projects (no trust store, no user setting).
  if [[ -n $NOCLAUDE ]]; then skip preflight-claude-host
  else
    for d in $P $PS; do
      (cd $d && bounded 120 $GT claude-host --project $d --write > $ROOT/${d:t}-claude-host.json 2> $ROOT/${d:t}-claude-host.err); r=$?
      print -r -- ${(F)HOSTFILES} >> $d/.git/info/exclude
      [[ $r == 0 && -f $d/.mcp.json && -f $d/.claude/settings.local.json && -d $d/.claude/skills/graphtraj-claude-host ]]
      ck $? preflight-claude-host "${d:t}: graphtraj claude-host --project <P> --write exit $r (.mcp.json, .claude/settings.local.json, the plugin; listed in its .git/info/exclude)"
    done
  fi
  verdict preflight "zsh $THIS layout" "report this output to the team; then: zsh $THIS cleanup" ;;

layout)
  say "layout (Main). Dialog: none. Network: none. (1) Single repository with committed configuration: root discovery from derived Worktrees, no <worktree>/docs link, unquoted unknown-Task message."
  need $P $ROOT
  hc layout layout $P $GT
  verdict layout "zsh $THIS artifacts" "report this output to the team" ;;

artifacts)
  say "artifacts (Main). Dialog: none. Network: none. (2) dependency_artifacts write gate in task_register and task_revise, task_graph edge artifacts, backup Mermaid labels."
  need $PG $ROOT; mkdir -p $ROOT/artifacts
  hc artifacts gate $PG $GT $ROOT/artifacts
  print -r -- "  evidence: $(print -r -- $ROOT/artifacts | san)/{graph.yml,mermaid.md}"
  verdict artifacts "zsh $THIS worker" "report this output and $ROOT/artifacts to the team" ;;

worker)
  say "worker (Main). Dialog: none expected (headless Worker and headless verified Main; nothing is answered or edited). Network: model turns. Bound: $WAIT s for the submission; per message 180 s for the Worker to end, 480 s for the Main, 300 s for the Worker's report. (3) A real Claude Code $WANT_CLAUDE Worker dispatched by RT's graphtraj delivery swarm in ${P:t}; its MCP definition from the launch record; an MCP server the Worker starts outside the project; send and resume from the verified Main."
  need $P $ROOT
  if [[ -n $NOCLAUDE ]]; then skip worker-claude; verdict worker "zsh $THIS budget" "report this output to the team"; exit; fi
  E=$ROOT/worker; mkdir -p $E
  helper swarm $P $GT sha1 $RT/bin $E 2>&1 | san | sed 's/^/  /'; ck $? worker-swarm "graphtraj delivery --swarm-input (role probe710.engineer, runtime claude, model $MODEL)"
  A=$(alias_of worker); [[ -n $A ]] || { verdict worker "" "report this output and $E to the team; then: zsh $THIS cleanup"; exit 1; }
  hc worker worker $P $WAIT $E sha1
  hc worker-send message $P send $A "SEND-710: use the GraphTraj MCP tool tasks, feature submit_report (describe it first if needed), to write your report engineer.md with the single line SEND-710 received. Then end your turn." $E SEND-710 300
  hc worker-resume message $P resume $A "RESUME-710: use the GraphTraj MCP tool tasks, feature submit_report, to write your report engineer.md again with the two lines SEND-710 received and RESUME-710 received. Then end your turn." $E RESUME-710 300
  verdict worker "zsh $THIS budget" "report this output and $(print -r -- $E | san) to the team; then: zsh $THIS cleanup" ;;

budget)
  say "budget (Main). Dialog: none expected (a headless verified Main runs only if the Worker is still live). Network: the rejected Worker may take model turns. Bound: 480 s per Main (interrupt, then retire), 60 s for the Worker to end. (4) A rejection counts one correction round; its idempotent repeat counts none; exceeding correction_rounds 0 delivers one notice."
  need $P $ROOT
  if [[ -n $NOCLAUDE ]]; then skip budget-correction-rounds; verdict budget "zsh $THIS sha256" "report this output to the team"; exit; fi
  mkdir -p $ROOT/budget
  hc budget budget $P $GT $ROOT/budget
  stopw budget-stop $P "$(alias_of worker)" $ROOT/budget
  verdict budget "zsh $THIS sha256" "report this output and $(print -r -- $ROOT/budget | san) to the team; then: zsh $THIS cleanup" ;;

sha256)
  say "sha256 (Main). Dialog: none expected (headless Worker; a headless verified Main only if the Worker is still live). Network: model turns. Bound: $WAIT s for the submission, 480 s for the Main. (5) A git init --object-format=sha256 single repository through setup, register, Worktree, commit, submit_result, decide_result, task_integrate, cleanup and doctor; a 40-hex OID refused."
  need $PS $ROOT; E=$ROOT/sha256; mkdir -p $E
  v=$(clean git -C $PS rev-parse --show-object-format 2>&1); [[ $v == sha256 ]]; ck $? sha256-format "${PS:t} object format $v (setup done in preflight)"
  if [[ -n $NOCLAUDE ]]; then skip sha256-worker
  else
    helper swarm $PS $GT sha256 $RT/bin $E 2>&1 | san | sed 's/^/  /'; ck $? sha256-swarm "graphtraj delivery --swarm-input in the SHA-256 repository"
    A=$(alias_of sha256)
    if [[ -n $A ]]; then
      hc sha256-worker worker $PS $WAIT $E sha256
      hc sha256-integrate integrate $PS $GT $E
      stopw sha256-stop $PS $A $E
      (cd $PS && bounded 300 $GT delivery cleanup --task-id 1 > $E/cleanup.txt 2>&1); ck $? sha256-cleanup "graphtraj delivery cleanup --task-id 1: $(tail -c 200 $E/cleanup.txt | tr '\n' ' ' | san)"
      left=($PS/.graphtraj/.agent-worktrees/1-*(N/)); (( $#left == 0 )); ck $? sha256-worktree-removed "Task Worktrees left: ${#left}"
    fi
  fi
  (cd $PS && bounded 120 $GT doctor > $E/doctor.txt 2>&1); ck $? sha256-doctor "graphtraj doctor exit 0: $(grep -m1 -i 'object\|sha256\|OK' $E/doctor.txt | san | cut -c1-160)"
  clean git -C $PS fsck --no-progress > /dev/null 2>&1; ck $? sha256-fsck "git fsck clean"
  verdict sha256 "zsh $THIS cleanup" "report this output and $(print -r -- $E | san) to the team; then: zsh $THIS cleanup" ;;

cleanup)
  say "cleanup (Main). Dialog: none expected (a headless verified Main runs only for a Worker still live). Bound: 480 s per Main. Stops only a Worker still live, removes the marked /tmp/graphtraj-710-* projects, <Harness>/tmp/710/verify and the rest of <Harness>/tmp/710 except backup/."
  for pair in "$P worker" "$PS sha256"; do
    d=${pair% *} a=$(alias_of ${pair#* } 2>/dev/null)
    [[ -f $d/$MARK && -f $ROOT/$MARK ]] && stopw cleanup-stop $d "$a" $ROOT/cleanup
  done
  for i in {1..20}; do [[ -z $(leftovers) ]] && break; sleep 1; done
  v=$(leftovers); [[ -z $v ]]; ck $? cleanup-processes "no process names a /tmp/graphtraj-710-* path${v:+: $(print -r -- $v | tr '\n' ';' | cut -c1-300 | san)}"
  [[ -n $v ]] && print -r -- "  to stop them yourself: pkill -f graphtraj-710-"
  for d in $P $PG $PS $PE $ROOT; do if [[ -f $d/$MARK ]]; then rm -rf $d; ck $? cleanup "$(print -r -- $d | san) removed"; else print -r -- "  $(print -r -- $d | san): no mark or absent, left alone"; fi; done
  for d in $TMPP/graphtraj-710-*(N/); do print -r -- "  $d: still present (no verify-710 mark), left alone"; done
  S=${ROOT:h}
  if [[ $S == */tmp/710 && -d $S ]]; then
    for d in $S/*(N) $S/.*(N); do [[ ${d:t} == backup ]] && continue; rm -rf $d; ck $? cleanup "$(print -r -- $d | san) removed"; done
    left=($S/*(N) $S/.*(N)); [[ ${(j: :)${left:t}} == (backup|) ]]; ck $? cleanup-kept "<Harness>/tmp/710 holds: ${${left:t}:-nothing}"
  fi
  verdict cleanup "zsh $WT/scripts/adopt-710/steps.zsh C    (after acceptance; rollback stays available: zsh ${ROOT:h}/backup/tools/steps.zsh R)" "report this output to the team" ;;

*) print -r -- "usage: zsh $THIS preflight|layout|artifacts|worker|budget|sha256|cleanup"; exit 2 ;;
esac
