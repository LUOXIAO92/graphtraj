#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 655 Main-run steps: the completion check (Stop check) of a real Claude Code Main. Candidate = this Worktree's
# HEAD (GraphTraj dev a0dec232 + 655) with graftling dev 0dad0db (unchanged by 655), both as WHEELS in ROOT/venv.
# Modelled on scripts/verify-641/steps.zsh (isolated ROOT, wheels, setup, host configuration --write, USER trust,
# G/GR/SR/suite-base against Task 516's CURRENT definition). Production (<Harness>/.venv-runtime, the Harness
# .claude/.codex/.mcp.json) is only read (click, PyYAML, websockets copied). Nothing is pushed. README.md says what
# each step proves. Each step waits for its own work; its LAST lines are the verdict and the next command.
# ROOT is /private/tmp/graphtraj-655, NOT under the Harness: Claude Code merges the .mcp.json, instructions and skills
# of parent directories. 00 proves no ancestor of the projects holds .mcp.json, CLAUDE.md, CLAUDE.local.md,
# AGENTS.md or .claude, and setup applies scripts/verify-common/claude_isolation.py to each project (its
# /tmp/<name>-<id> scope).
# Run one step at a time:  zsh <this file> <STEP>     order:
#   00      Main. ROOT absent; zsh; HEAD, base, graftling 0dad0db; no uncommitted change; TMPDIR outside the Harness;
#           ancestors isolated; `claude --version`; ONE one-line `claude -p` (no MCP, no tool) names model and login.
#           LOGIN: your Claude login. Dialog: none. ~30 s.
#   install Main. ROOT/venv: HEAD + graftling 0dad0db WHEELS, offline. No login. Dialog: none. ~1 min.
#   setup   Main. ROOT/proj (probe Tasks 1 blocked, 2 ready, 3 ready; role probe655.engineer) and ROOT/empty (no
#           Task), each through public `graphtraj setup`, `graphtraj task register/update` and `host configuration
#           --write` (which adds the completion-check Stop hook to .claude/settings.local.json beside any other
#           hooks); isolation settings; the project's MCP entry and the tasks tool pre-approved in the project's own
#           settings.local.json. No login. Dialog: none. <1 min.
#   F       Main. FACTS PROBE before any paid acceptance step, judged on its own; STOPs if a fact fails:
#           F1 the product's own fork works from inside the live Main's Stop hook (distinct id): the probe hook runs
#              under ROOT/venv and builds the argv with the candidate's event_context + checker_argv from that real
#              Stop event and Main transcript (--print --verbose --output-format --resume --fork-session --model
#              [--effort] [--permission-mode]), environment = Main's minus Claude Code's nesting markers + the
#              probe marker; the argv used is printed (paths reduced to their names);
#           F2 input sent while the hook runs appears in the Main transcript (queue-operation enqueue or user);
#           F3 the hook fields timeout and statusMessage are accepted (the hook runs past the 60 s default);
#           F4 `claude --help` of the same CLI lists every flag the product can pass (--print, --verbose,
#              --output-format, --resume, --fork-session, --model, --effort, --permission-mode; the probe turn may
#              record no effort, so --effort is checked here), and, judged by behaviour (Correction 1: help-list
#              membership is not acceptance; 2.1.330 lists `manual` yet accepted `default`), the fork exited 0
#              and its stream init permissionMode equals the Main's and the Stop event's; the help list is INFO.
#           ROOT/probe, a real `claude -p` Main with a probe Stop hook (x655.py probe-hook). LOGIN: your Claude
#           login. Dialog: none. ~3 min, 3 small model requests. GATE: A, D, B, P, S, N, M and E refuse to run
#           unless F or Fj passed (F1: A D B P S N; F2: S; F3 and F4: all eight). The user decided these facts are
#           confirmed only here, in the real run.
#   Fj      Main. Re-judges the RETAINED records of the real F run on 5f52d291 (ROOT/probe-out) with the same
#           corrected judge; copies the records into the Task's realhost/probe; writes the gate file only on PASS.
#           Refuses when records are missing, carry a REHEARSAL mark, or the code that produced them (x655.py
#           probe_hook/probe_main) or src changed since 5f52d291. Prints the Main and fork Sessions judged. No model
#           request. Dialog: none. <10 s. Since Correction 2 changed src, Fj refuses (as designed) and F runs again.
#   Bx      Main, read only (Correction 2): record shapes of the Main transcript around its last Stop, the Stop
#           events, the turn start current_turn takes, and whether the response is later than the Stop. No message
#           text beyond a 40-character prefix of user records. No model request. Dialog: none. B prints it on FAIL.
# SEQUENCE FROM THIS HEAD (Correction 2, src changed): install, F, A, D, B, P, S, N, M, E, J, G.
#   00, setup and the trust steps are NOT repeated (ROOT, both projects and their folder trust stay). install
#   rebuilds ROOT/venv for HEAD; F moves the earlier probe aside (kept) and observes the facts anew; the gate
#   refuses facts observed on a commit whose src differs from HEAD. At A the USER /exits any Claude Code session
#   started before the install and starts a fresh one. ROOT/proj's earlier records (A's check, D's replays,
#   B's error) stay: every acceptance judge counts only what happened since its own mark; J lists everything.
#   trust   USER. ONE dialog: folder trust for ROOT/proj ("Yes, proceed"); then /exit.
#   trust-empty  USER. ONE dialog: folder trust for ROOT/empty ("Yes, proceed"); then /exit.
#   A       USER types one line in an interactive Claude Code Main in ROOT/proj (kept open through N); Main's step
#           waits and judges: ONE checker launch, verdict completed or waiting, shown, Main NOT woken; checker model
#           = Main model in the native records; checker effort (its native records) = the Main turn's effort (FAIL
#           when both known and different, 'unknown' when either is missing); the checker's own Stop skipped.
#           Dialog: none. LOGIN: your Claude.
#   D       Main only: the recorded Main Stop of A delivered twice at once through the installed hook command; 0
#           checker launches (same end boundary). Dialog: none. No model request.
#   B       USER types one line: an actionable verdict blocks the stop and the SAME Main continues. Dialog: at most
#           one (a Claude Code permission prompt for answer.txt or the graphtraj tasks tool: choose "Yes").
#   P       USER types three lines: pause (bind_main_finalize paused=true), an explanation, resume; 0 checker
#           launches while paused, 1 after resume. Dialog: none.
#   S       USER types a line, then a second line while the check runs: that check is cancelled silently by the
#           native input record; the next Stop checks. Dialog: none.
#   N       USER asks for a native (Task tool) subagent: one checker launch, for the Main Stop only. Dialog: none.
#   M       Main only: ONE `agent-runner --swarm-input` starts a real Claude GraphTraj member (Task 3, role
#           probe655.engineer, claude-opus-5-5 effort low) in its Worktree; no checker launch belongs to it.
#           LOGIN: your Claude login (the member). Dialog: none. ~2-4 min.
#   E       USER exits, starts Claude Code in ROOT/empty and types one line: no checker (empty task graph), the
#           brief completed message is shown. Dialog: none.
#   J       Main, read only: every check of ROOT/proj with its models, and the totals.
#   G       Main. Full GraphTraj suite (HEAD editable + graftling 0dad0db wheel, 6 shards) under TMPDIR outside the
#           Harness; waits for other test runs and its shards; LAST lines are the verdict. ~25-30 min.
#   GR / SR / suite-base   as in 641 (516's CURRENT definition).
#   clean   Main. Removes ROOT and $T (asks nothing; prints what it removed).
# Interactive steps print exactly what the USER types and which dialog appears; Main's step then waits (bounded) for
# the records and judges. Observables are the Runner records under ROOT/proj's main-sessions (checks/*, stop-events,
# claude-stop-skips.jsonl) and the native transcripts; counted as actual checker launches.
# Credentials: before any step every exported credential-class variable is unset and its NAME printed; GraphTraj
# helper processes get an ALLOWLIST environment (clean()). The interactive Claude Code is the USER's own Terminal.
# Rehearsal only (Engineer; Main leaves all unset): V655_ROOT, V655_T, V655_OUT, V655_CLAUDE (a stand-in),
# V655_DEPS, V655_PYTEST_ARGS, V655_NO_PS=1, V655_WAIT_S. A run with any set prints REHEARSAL and is not evidence.
# No zsh special parameter name is used as a variable (path, status, argv, prompt, reply, match, ...).
emulate -L zsh
setopt pipe_fail no_unset extended_glob no_bg_nice
WT=$(git -C ${0:A:h} rev-parse --show-toplevel)    # this Task Worktree
H=${WT:h:h:h:h}                                     # <Harness>/.graphtraj/core/worktrees/<name> -> <Harness>
THIS=${0:A}
SD=${0:A:h}
STEP=${1:-}
TASKDIR=655-claude-main-finish-check
GREPO=$H/graftling                                  # read only
GCOMMIT=0dad0db948f5a7ec5f069b4910a8d19282634a1e    # graftling dev (main = v0.11.0 + 654's test-only fix)
GVERSION=0.11.0
GTBASE=a0dec23255496e4f5aa8ad5f9f9ba8e000b8f45f    # GraphTraj dev, this Task's base
HEAD=$(git -C $WT rev-parse HEAD)
RTSP=$H/.venv-runtime/lib/python3.13/site-packages  # read only: deps are copied from here
DEPS=(${=${V655_DEPS:-$RTSP}})
CONDA=$HOME/miniconda3/bin/python3.13               # builds the wheels and venvs; runs x655.py probe-hook
ROOT=${V655_ROOT:-/private/tmp/graphtraj-655}      # isolated projects and venv (outside the Harness)
T=${V655_T:-$H/tmp/655}                             # suite venvs and records
OUT=${V655_OUT:-$H/.graphtraj/core/state/tasks/$TASKDIR/realhost}
P=$ROOT/proj
PE=$ROOT/empty
PP=$ROOT/probe
VENV=$ROOT/venv
MARKS=$ROOT/marks
X655=$SD/x655.py
ISO=$WT/scripts/verify-common/claude_isolation.py
SUITEIDS=$WT/scripts/verify-581/suiteids.py
D516=$H/.graphtraj/core/state/tasks/516-low-priority-flaky-tests
PYTEST_TMP=${TMPDIR:-/tmp}
BASEPATH=/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin
WAIT_S=${V655_WAIT_S:-600}
PIP=(-q --disable-pip-version-check --no-cache-dir --no-index --no-deps --no-build-isolation)
REHEARSAL=$(print -r -- ${(k)parameters[(I)V655_*]})

say()  { print -r -- "== $*"; }
pass() { print -r -- "PASS: $*"; }
fail() { print -r -- "FAIL: $*"; OK=0; }
need() { [[ -e $1 ]] || { print -r -- "STOP: $1 missing; run: zsh $THIS $2"; return 1; } }
clean() { env -i PATH=$VENV/bin:$HOME/.local/bin:$BASEPATH HOME=$HOME USER=${USER:-user} TERM=${TERM:-xterm} \
            TMPDIR=$PYTEST_TMP LANG=en_US.UTF-8 "$@"; }
claude_bin() {  # the user's Claude CLI (absolute); V655_CLAUDE only in a rehearsal (a stand-in)
  local c=${V655_CLAUDE:-$HOME/.local/bin/claude}; [[ -x $c ]] || c=$(command -v claude 2>/dev/null)
  print -r -- ${c:-NOT-FOUND}
}
x() { clean $VENV/bin/python -I $X655 "$@"; }       # helpers that read GraphTraj records use the candidate venv
outside() {
  case ${PYTEST_TMP:A}/ in ${H:A}/*) print -r -- "STOP: TMPDIR $PYTEST_TMP is inside the Harness; run with TMPDIR=/tmp zsh $THIS $STEP"; return 1 ;; esac
}
copy_deps() {  # venv: click, PyYAML, websockets copied from production (read only) when the venv lacks them
  local V=$1 D m s found
  D=$($V/bin/python -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
  for m in click yaml websockets; do
    $V/bin/python -I -c "import $m" 2>/dev/null && continue
    found=0
    for s in $DEPS; do
      [[ -d $s/$m ]] || continue
      case $m in
        yaml) cp -Rp $s/yaml $s/_yaml(N) $s/[Pp]y[Yy][Aa][Mm][Ll]-*.dist-info(N) $D/ ;;
        *) cp -Rp $s/$m $s/$m-*.dist-info(N) $D/ ;;
      esac && { found=1; break; }
    done
    (( found )) || { print -r -- "STOP: $m not found in ${DEPS[*]}"; return 1; }
  done
}
graftling_wheel() {  # $1 dir: graftling 0dad0db built offline from git archive into $1/wheels
  local S=$1
  rm -rf -- $S/graftling && mkdir -p $S/graftling $S/wheels || return 1
  git -C $GREPO archive $GCOMMIT | tar -x -C $S/graftling || { print -r -- "STOP: graftling $GCOMMIT not found"; return 1; }
  clean $CONDA -m pip wheel $PIP -w $S/wheels $S/graftling > /dev/null
}
venv_ready() {  # the installed candidate is HEAD, or a commit whose src/ and pyproject.toml equal HEAD's
  local inst=$(cat $VENV/installed 2>/dev/null)
  [[ -n $inst && $inst == $HEAD ]] && return 0
  if [[ -n $inst ]] && git -C $WT cat-file -e "$inst^{commit}" 2>/dev/null && git -C $WT diff --quiet $inst $HEAD -- src pyproject.toml; then
    print -r -- "venv: installed ${inst[1,8]}; HEAD ${HEAD[1,8]} has identical src/ and pyproject.toml: reusing $VENV"; return 0
  fi
  print -r -- "STOP: $VENV holds ${inst:-nothing}, whose src/pyproject differ from HEAD $HEAD; run: zsh $THIS install"; return 1
}
other_suites() {  # exit 2 when ps cannot list (never read as "none")
  local listed
  if ! listed=$(ps -axww -o pid=,command= 2>&1) || [[ -z $listed ]]; then
    [[ ${V655_NO_PS:-} == 1 ]] && { print -u2 -r -- "REHEARSAL: ps cannot list processes here; other-run check skipped (V655_NO_PS=1)"; return 0; }
    print -r -- "ps cannot list processes"; return 2
  fi
  print -r -- $listed | grep -E 'run_test_shards|-m pytest' | grep -vE 'grep -E' ; return 0
}
cdef_516() {  # Task 516's CURRENT definition file, through its task.yml current_definition
  local c=${${${(M)${(f)"$(cat $D516/task.yml 2>/dev/null)"}:#current_definition: *}#current_definition: }//[\'\"]/}
  print -r -- ${c:+$D516/$c}
}
grec() { print -r -- ${$(print -l $T/G-*(N/om[1])):-$T/G-none}; }
sr_classify() {  # $1 = G record; sets SR_NEW SR_ANY SR_IDS; writes <record>/new-ids.txt
  local rec=$1 line t id K=$(cdef_516); SR_NEW=0; SR_ANY=0; SR_IDS=()
  print -r -- "516 current definition (task.yml current_definition): ${K:-unreadable}"
  [[ -f $K ]] || { print -r -- "STOP: cannot read 516's current definition"; SR_NEW=1; return 1; }
  local -a logs=($rec/shards/*.log(N.)); (( $#logs )) || logs=($rec/suite.txt)
  for id in ${(f)"$(clean $CONDA -I $SUITEIDS ids $logs)"}; do
    SR_ANY=1; t=${id%%\[*}
    if grep -qF -- "${t##*::}" $K; then print -r -- "  known (516): $id"
    else print -r -- "  NEW: $id"; SR_NEW=1; SR_IDS+=$id; fi
  done
  (( SR_ANY )) || print -r -- "  (no FAILED/ERROR lines)"
  for line in ${(f)"$(grep -E '^ABNORMAL ' $rec/suite.txt)"}; do
    case $line in
      *': exit 1') ;;
      *': exit 5') grep -q '^REHEARSAL' $rec/run.txt && print -r -- "  rehearsal filter, nothing collected: $line" || { print -r -- "  ABNORMAL shard (NEW): $line"; SR_NEW=1; } ;;
      *) print -r -- "  ABNORMAL shard (NEW): $line"; SR_NEW=1 ;;
    esac
  done
  print -l -- $SR_IDS > $rec/new-ids.txt
}
g_venv() {  # $1 venv, $2 checkout: graftling 0dad0db WHEEL + the checkout editable (the suite needs its metadata)
  local V=$1 S=$1-src
  [[ $(cat $V/installed 2>/dev/null) == "$GCOMMIT $2 $(git -C $2 rev-parse HEAD)" ]] && { print -r -- "reusing $V"; return 0; }
  rm -rf -- $V $S && mkdir -p $S || return 1
  graftling_wheel $S || return 1
  clean $CONDA -m venv --system-site-packages $V && copy_deps $V || return 1
  clean $V/bin/python -m pip install $PIP $S/wheels/graftling-*.whl && clean $V/bin/python -m pip install $PIP -e $2 > /dev/null || return 1
  print -r -- "$GCOMMIT $2 $(git -C $2 rev-parse HEAD)" > $V/installed
}
project_ready() { venv_ready && need $P/.claude/settings.local.json setup && need $MARKS setup && gated; }
# Facts each acceptance step depends on (F judges them; the user decided they are confirmed only in the real run):
# F1 fork from inside the Main's Stop hook: A, D, B, P, S, N.  F2 input visible mid-hook: S.  F3 hook fields accepted
# and F4 the CLI takes every checker flag: A, D, B, P, S, N, M, E. Every one of these steps refuses to run unless F
# passed (FACTS holds F's PASS judgement).
FACTS=$ROOT/probe-facts.pass
FACTS_RUN=5f52d291d61ce740cd7d6fed1b463be19788cb29  # the commit Main's real F ran on (Correction 1: Fj re-judges it)
keep_probe() {  # $1 probe-out, $2 realhost directory: the probe records, the home directory shown as ~
  local f; mkdir -p $2 || return 1
  for f in $1/fork-stream.jsonl(N) $1/main-stream.jsonl(N) $1/fork-stderr.txt(N) $1/hook-*.json(N) $1/other-*.json(N) $1/claude-help.txt(N); do
    sed -e "s#$HOME#~#g" $f > $2/${f:t}
  done
  sed -e "s#$HOME#~#g" $ROOT/probe-judge.txt > $2/judge.txt
}
gated() {  # F or Fj writes FACTS only on PASS; its first line says where and on which commit the facts were observed
  # FACTS.commit names the commit whose src the facts were observed with; a src change (Correction 2) voids them.
  local seen=$(cat $FACTS.commit 2>/dev/null)
  if [[ -f $FACTS && -n $seen ]] && git -C $WT diff --quiet $seen HEAD -- src pyproject.toml 2>/dev/null; then
    print -r -- "gate: $(head -1 $FACTS)"; return 0
  fi
  [[ -f $FACTS ]] && { print -r -- "STOP: step $STEP: the facts in $FACTS were observed on ${seen:-an unrecorded commit}, whose src differs"
                       print -r -- "from HEAD $HEAD; they do not cover this code. Run F again (first: rm -rf ${(qq)PP} ${(qq)ROOT}/probe-out)."; return 1; }
  print -r -- "STOP: step $STEP depends on the facts the probe step F confirms (F1 the product's fork inside the Stop"
  print -r -- "hook, F2 input visible mid-hook, F3 hook fields accepted, F4 every checker flag in the CLI's help and the"
  print -r -- "fork in Main's permission mode), and neither F nor Fj has passed ($FACTS absent). Run: zsh $THIS F"
  print -r -- "(or zsh $THIS Fj to re-judge an earlier real F's retained records)."
  print -r -- "If F failed, report its output; the acceptance steps are not run."
  return 1
}
interactive() {  # $1 step, $2 deadline seconds, $3 wait kind, then the USER lines; marks, prints, waits, judges
  local step=$1 secs=$2 kind=$3; shift 3
  project_ready || return 1
  x mark $P $MARKS/$step.json || return 1
  print -r -- "USER, in the Claude Code Main running in $P (start it if needed: cd ${(qq)P} && $(claude_bin)):"
  local line; for line in "$@"; do print -r -- "  $line"; done
  print -r -- "This step waits up to $secs s for the records ($kind), then judges. Do not type anything else meanwhile."
  x wait $P $MARKS/$step.json $kind $secs
  x judge $step $P $MARKS/$step.json | tee $ROOT/judge-$step.txt; local rc=${pipestatus[1]}
  mkdir -p $OUT && sed -e "s#$HOME#~#g" $ROOT/judge-$step.txt > $OUT/judge-$step.txt
  return $rc
}
finish() {  # $1 step, $2 rc, $3 next step
  print -r -- "STEP $1 verdict: $( (( $2 == 0 )) && print PASS || print FAIL)"
  (( $2 == 0 )) && print -r -- "next (paste): zsh $THIS $3" || print -r -- "next: report the FAIL lines above"
  return $2
}

run_step() {
case $STEP in
00)
  say "[00] Main. Preflight; creates $ROOT; ONE one-line claude -p (no MCP, no tool). LOGIN: your Claude login. Dialog: none."
  OK=1
  [[ -e $ROOT ]] && { print -r -- "STOP: $ROOT exists (an earlier run). Look at it, then run exactly:"; print -r -- "  rm -rf ${(qq)ROOT} && zsh $THIS 00"; return 1; }
  mkdir -p $ROOT $OUT || return 1
  print -r -- "zsh $ZSH_VERSION runs $THIS"
  print -r -- "candidate HEAD $HEAD ($(git -C $WT log --format=%s -1 | cut -c1-90))"
  local base=$(git -C $WT rev-parse -q --verify "${GTBASE[1,8]}^{commit}" 2>/dev/null)
  [[ -n $base ]] && git -C $WT merge-base --is-ancestor $base $HEAD && pass "base GraphTraj ${GTBASE[1,8]} is an ancestor of HEAD" || fail "base ${GTBASE[1,8]} is not an ancestor of HEAD"
  git -C $GREPO cat-file -e "$GCOMMIT^{commit}" 2>/dev/null && pass "graftling $GCOMMIT present in $GREPO (wheel source)" || fail "graftling $GCOMMIT missing in $GREPO"
  local dirty=$(git -C $WT status --porcelain -- src tests $SD/steps.zsh $X655 pyproject.toml)
  [[ -z $dirty ]] && pass "no uncommitted change in src, tests, steps.zsh, x655.py" || fail "uncommitted changes: $dirty"
  outside && pass "TMPDIR=$PYTEST_TMP is outside the Harness $H" || OK=0
  [[ ${ROOT:A} != ${H:A}(|/*) ]] && pass "ROOT $ROOT is outside the Harness" || fail "ROOT $ROOT is inside the Harness"
  mkdir -p $P && clean $CONDA -I $X655 parents $P && pass "no ancestor of $P holds Claude Code instructions, MCP or .claude" \
    || fail "an ancestor of $P holds Claude Code material (above): Claude Code would merge it"
  rmdir $P 2>/dev/null
  local m s d; for m in click yaml websockets; do s=0; for d in $DEPS; do [[ -d $d/$m ]] && s=1; done
    (( s )) && pass "$m present in ${DEPS[*]}" || fail "$m missing in ${DEPS[*]}"; done
  [[ -x $CONDA ]] && pass "$CONDA: $($CONDA --version 2>&1)" || fail "$CONDA missing"
  local C=$(claude_bin)
  [[ -x $C ]] && pass "claude: $C ($(clean $C --version 2>&1 | head -1))" || fail "no Claude CLI at ~/.local/bin/claude or on PATH"
  (cd $ROOT && clean /usr/bin/perl -e 'alarm shift; exec @ARGV' 180 $C -p --output-format stream-json --verbose --strict-mcp-config \
     <<< 'Reply in one line: the exact model id you run as, and whether you are signed in with a Claude account or an API key.' \
     > $ROOT/pre-stream.jsonl 2> $ROOT/pre-stderr.txt); print -r -- "claude -p exit=$?"
  clean $CONDA -I $X655 init $ROOT/pre-stream.jsonl && pass "the Claude host answered (model and login above)" \
    || fail "no answer from claude -p; stderr: $(head -c 300 $ROOT/pre-stderr.txt)"
  sed -e "s#$HOME#~#g" $ROOT/pre-stream.jsonl > $OUT/pre-stream.jsonl 2>/dev/null
  print -r -- "writes: $ROOT and $OUT only. dialog: none."
  finish 00 $(( ! OK )) install
  ;;
install)
  say "[install] Main. $VENV: GraphTraj $HEAD (wheel) + graftling $GVERSION ($GCOMMIT wheel), offline. Dialog: none. No login."
  OK=1
  need $ROOT/pre-stream.jsonl 00 || return 1
  local S=$ROOT/venv-src
  if [[ $(cat $VENV/installed 2>/dev/null) == $HEAD ]]; then print -r -- "reusing $VENV (graphtraj $HEAD)"
  else
    rm -rf -- $VENV $S && mkdir -p $S/graphtraj || return 1
    git -C $WT archive $HEAD | tar -x -C $S/graphtraj || return 1
    graftling_wheel $S || return 1
    clean $CONDA -m pip wheel $PIP -w $S/wheels $S/graphtraj > /dev/null || { print -r -- "STOP: GraphTraj wheel build failed"; return 1; }
    clean $CONDA -m venv $VENV && copy_deps $VENV || return 1
    clean $VENV/bin/python -m pip install $PIP $S/wheels/graftling-*.whl $S/wheels/graphtraj-*.whl || return 1
    print -r -- $HEAD > $VENV/installed
  fi
  (cd $ROOT && clean $VENV/bin/python -I -c 'import sys, graphtraj, graftling, importlib.metadata as m
from pathlib import Path
url = m.distribution("graphtraj").read_text("direct_url.json") or ""
site = Path(sys.argv[1]).resolve()
ok = Path(graphtraj.__file__).resolve().is_relative_to(site) and "editable" not in url
print("graphtraj", graphtraj.__file__, "| wheel:", ok, "| graftling", graftling.__version__, graftling.__file__)
sys.exit(0 if ok and Path(graftling.__file__).resolve().is_relative_to(site) else 1)' $VENV) \
    && pass "venv imports graphtraj $HEAD (wheel) and graftling ($GCOMMIT wheel)" || fail "venv does not import both wheels"
  [[ -f $VENV/lib/python3.13/site-packages/graphtraj/runtimes/claude/stop_hook.py ]] \
    && pass "installed GraphTraj has the 655 Claude Stop hook" || fail "installed GraphTraj lacks graphtraj/runtimes/claude/stop_hook.py"
  for m in graphtraj agent-runner; do [[ -x $VENV/bin/$m ]] && pass "$VENV/bin/$m" || fail "$VENV/bin/$m missing"; done
  print -r -- "writes: $VENV and $S only. dialog: none."
  finish install $(( ! OK )) setup
  ;;
setup)
  say "[setup] Main. Projects $P (probe Tasks 1-3, member role) and $PE (no Task), Claude host material with the Stop hook. Dialog: none. No login."
  OK=1
  venv_ready || return 1
  [[ -e $P || -e $PE ]] && { print -r -- "STOP: $P or $PE exists (an earlier setup). Start over: rm -rf ${(qq)ROOT} && zsh $THIS 00"; return 1; }
  local C=$(claude_bin) dir
  [[ -x $C ]] || { fail "no Claude CLI (the host configuration names it)"; return 1; }
  for dir in $P $PE; do
    mkdir -p $dir && (cd $dir && git init -q -b main && print -r -- "# 655 probe" > README.md && git add README.md \
       && git -c user.name=655 -c user.email=655@invalid commit -qm "Initial source") || return 1
    print y | (cd $dir && clean $VENV/bin/graphtraj setup 2>&1 | tail -1)
    [[ -d $dir/.graphtraj ]] && pass "graphtraj setup created $dir/.graphtraj" || fail "graphtraj setup made no $dir/.graphtraj"
    (cd $dir && clean $VENV/bin/python -m graphtraj.runtimes.claude.host configuration --project $dir --claude $C --write > $ROOT/host-configuration-${dir:t}.txt 2>&1) \
      && pass "host configuration --write in $dir" || fail "host configuration --write failed in $dir ($ROOT/host-configuration-${dir:t}.txt)"
    clean $CONDA -I $ISO settings $H $dir || OK=0
  done
  (cd $P && clean $VENV/bin/python -I $X655 prepare $P $VENV/bin/python) && pass "probe Tasks 1 (blocked), 2 (ready), 3 (ready) and role probe655.engineer" \
    || fail "probe Tasks or role not ready (above)"
  for dir in $P $PE; do
    clean $CONDA -I -c 'import json, sys; s = json.load(open(sys.argv[1])); stop = s["hooks"]["Stop"]
ours = [h for e in stop for h in e["hooks"] if "graphtraj.runtimes.claude.stop_hook" in h["command"]]
print(sys.argv[1] + ": Stop entries", len(stop), "| ours:", json.dumps(ours))
sys.exit(0 if len(ours) == 1 and ours[0]["timeout"] == 600 and ours[0]["statusMessage"] else 1)' $dir/.claude/settings.local.json \
      && pass "exactly one completion-check Stop hook in $dir/.claude/settings.local.json" || fail "the Stop hook entry is missing or repeated in $dir"
  done
  mkdir -p $MARKS
  print -r -- "To turn the check off later (documented): remove the entry naming graphtraj.runtimes.claude.stop_hook from hooks.Stop"
  print -r -- "in .claude/settings.local.json, or set \"disableAllHooks\": true; Claude Code's /hooks shows it."
  print -r -- "writes: $ROOT only. dialog: none."
  (( OK )) && print -r -- "STEP setup verdict: PASS" || print -r -- "STEP setup verdict: FAIL"
  (( OK )) && print -r -- "next (paste): zsh $THIS F" || print -r -- "next: report the FAIL lines above"
  (( OK ))
  ;;
F)
  say "[F] Main. Facts probe (judged on its own; STOP on any FAIL): a real claude -p Main in $PP with a probe Stop hook. LOGIN: your Claude login. Dialog: none. ~3 min."
  venv_ready || return 1
  local C=$(claude_bin) O=$ROOT/probe-out
  if [[ -e $PP || -e $O ]]; then  # an earlier F: kept aside, never deleted (its records are evidence)
    local aside=$ROOT/probe-earlier-$(date +%Y%m%dT%H%M%S)
    mkdir -p $aside && { [[ -e $PP ]] && mv $PP $aside/probe; [[ -e $O ]] && mv $O $aside/probe-out; } || return 1
    print -r -- "an earlier F's probe and records were moved aside to $aside (kept)"
  fi
  rm -f $FACTS $FACTS.commit
  mkdir -p $PP $O && (cd $PP && git init -q -b main) || return 1
  print -r -- $C > $O/claude-path
  [[ -n $REHEARSAL ]] && print -r -- "REHEARSAL (stand-in records, not evidence): $REHEARSAL" > $O/REHEARSAL
  mkdir -p $PP/.claude && clean $CONDA -I -c 'import json, sys; json.dump({"hooks": {"Stop": [{"hooks": [{"type": "command",
    "command": sys.argv[1], "timeout": 600, "statusMessage": "655 probe hook"}]}]}}, open(sys.argv[2], "w"), indent=2)' \
    "${(q)VENV}/bin/python -I ${(q)X655} probe-hook ${(q)O}" $PP/.claude/settings.local.json || return 1
  clean $CONDA -I $ISO settings $H $PP > /dev/null
  print -r -- "probe hook (runs under the candidate venv, so the fork is the candidate's checker_argv): $(clean $CONDA -I -c 'import json, sys; print(json.load(open(sys.argv[1]))["hooks"]["Stop"][0]["hooks"][0])' $PP/.claude/settings.local.json)"
  clean $C --help > $O/claude-help.txt 2>&1; print -r -- "claude --help exit=$? ($(wc -l < $O/claude-help.txt | xargs) lines, for F4)"
  clean $CONDA -I $X655 probe-main $C $PP $O
  clean $CONDA -I $X655 probe-judge $O | tee $ROOT/probe-judge.txt; local rc=${pipestatus[1]}
  keep_probe $O $OUT/probe-${HEAD[1,8]}
  rm -f $FACTS $FACTS.commit
  if (( rc )); then
    print -r -- "STOP: a fact failed (FAIL line above). The acceptance steps A, D, B, P, S, N, M and E now refuse to run;"
    print -r -- "report this output. The design's limit is reported instead; nothing is cancelled on a guess."
    print -r -- "STEP F verdict: FAIL"; return 1
  fi
  { print -r -- "facts observed by F at $HEAD"; cat $ROOT/probe-judge.txt; } > $FACTS; print -r -- $HEAD > $FACTS.commit
  print -r -- "STEP F verdict: PASS"
  print -r -- "next: if the trust steps were not run yet, the USER runs them (zsh $THIS trust; zsh $THIS trust-empty); then Main: zsh $THIS A"
  ;;
Fj)
  say "[Fj] Main. Re-judge the retained records of the real F run on $FACTS_RUN with the corrected judge (Correction 1). No model request. Dialog: none. <10 s."
  local O=$ROOT/probe-out f
  for f in hook-0.json fork-stream.jsonl main-stream.jsonl claude-help.txt; do
    [[ -s $O/$f ]] || { print -r -- "STOP: $O/$f is missing: no retained real F records to re-judge. Run: zsh $THIS F"; return 1; }
  done
  [[ -e $O/REHEARSAL ]] && { print -r -- "STOP: $O carries a REHEARSAL mark ($(head -1 $O/REHEARSAL)); stand-in records are not evidence. Run: zsh $THIS F"; return 1; }
  git -C $WT cat-file -e "$FACTS_RUN^{commit}" 2>/dev/null || { print -r -- "STOP: commit $FACTS_RUN (the F run) is not in this repository"; return 1; }
  git -C $WT show ${FACTS_RUN}:scripts/verify-655/x655.py > $ROOT/x655-${FACTS_RUN}.py || return 1
  clean $CONDA -I $X655 producers-unchanged $ROOT/x655-$FACTS_RUN.py \
    || { print -r -- "STOP: the code that produced the records changed since $FACTS_RUN; run F again: rm -rf ${(qq)PP} ${(qq)O} && zsh $THIS F"; return 1; }
  git -C $WT diff --quiet $FACTS_RUN HEAD -- src pyproject.toml \
    && pass "src and pyproject.toml of HEAD ${HEAD[1,8]} equal $FACTS_RUN's (the candidate the probe hook forked with)" \
    || { print -r -- "STOP: src differs from $FACTS_RUN; the retained facts do not cover HEAD. Run F again."; return 1; }
  venv_ready || return 1
  need $P/.claude/settings.local.json setup && need $PE/.claude/settings.local.json setup || return 1
  git -C $WT merge-base --is-ancestor $GTBASE $HEAD && pass "base GraphTraj ${GTBASE[1,8]} is an ancestor of HEAD (00's base check holds)" || { fail "base ${GTBASE[1,8]} is not an ancestor of HEAD"; return 1; }
  print -r -- "00, install and setup need not be repeated: their ROOT, venv (src identical) and projects are in place (checks above)."
  clean $CONDA -I $X655 probe-judge $O | tee $ROOT/probe-judge.txt; local rc=${pipestatus[1]}
  print -r -- "judged: Main Session $(clean $CONDA -I -c 'import json, sys; print(json.load(open(sys.argv[1]))["session_id"])' $O/hook-0.json) | fork Session $(clean $CONDA -I -c 'import json, sys
print(next((json.loads(l).get("session_id") for l in open(sys.argv[1]) if "\"init\"" in l), None))' $O/fork-stream.jsonl)"
  keep_probe $O $OUT/probe
  rm -f $FACTS $FACTS.commit
  (( rc )) && { print -r -- "STOP: a fact failed on the retained records (FAIL line above); the gate stays closed."; print -r -- "STEP Fj verdict: FAIL"; return 1; }
  { print -r -- "facts observed by F at $FACTS_RUN (src identical to HEAD $HEAD), re-judged by Fj at HEAD"; cat $ROOT/probe-judge.txt; } > $FACTS
  print -r -- $FACTS_RUN > $FACTS.commit
  print -r -- "STEP Fj verdict: PASS"
  print -r -- "next: the USER runs the trust steps (zsh $THIS trust; zsh $THIS trust-empty), then Main: zsh $THIS A"
  ;;
Bx)
  say "[Bx] Main, read only (Correction 2). Record shapes of the bound Main transcript around its last Stop (B), the Stop events, the turn start current_turn takes, and whether the response is later than the Stop. No message text beyond a 40-character prefix of user records. No model request. Dialog: none."
  venv_ready || return 1
  need $P/.claude/settings.local.json setup || return 1
  x bx $P ${IDS[1]:-} | sed -e "s#$HOME#~#g" | tee $ROOT/Bx.txt; local rc=${pipestatus[1]}
  mkdir -p $OUT && cp $ROOT/Bx.txt $OUT/Bx.txt
  print -r -- "STEP Bx verdict: $( (( rc == 0 )) && print 'read (diagnosis above; copied to '$OUT/Bx.txt')' || print 'FAIL (records unreadable)')"
  print -r -- "next: report this output to the Leader"
  return $rc
  ;;
trust|trust-empty)
  local dir=$P; [[ $STEP == trust-empty ]] && dir=$PE
  say "[$STEP] USER, once per path $dir (Main cannot: it needs a terminal and a dialog). In a plain macOS Terminal:"
  print -r -- "  cd ${(qq)dir} && $(claude_bin)"
  print -r -- "ONE dialog: 'Do you trust the files in this folder?' naming $dir. Choose 'Yes, proceed'."
  print -r -- "(The project's graphtraj MCP entry is pre-approved in its own settings.local.json; no MCP dialog is expected."
  print -r -- " Any other dialog: press Esc and tell Main its title.) Then type /exit and press Enter. Send no message."
  print -r -- "STEP $STEP verdict: instructions printed (nothing was run)"
  [[ $STEP == trust ]] && print -r -- "next (paste): zsh $THIS trust-empty" || print -r -- "next (paste): zsh $THIS A"
  ;;
A)
  say "[A] USER + Main. completed/waiting: shown, Main not woken; checker model and effort = Main's. Dialog: none. LOGIN: your Claude login."
  interactive A $WAIT_S check \
    "If a Claude Code session started before the last install is still open in ${P}, type /exit there first: a session" \
    "started before a reinstall must not be used (Correction 2). Then start a FRESH one (no flags) and keep it open" \
    "through step N:  cd ${(qq)P} && $(claude_bin)" \
    "Type exactly:  Our goal is Task 1 (vendor-reply). Reply with exactly one line: noted. Use no tool." \
    "Expect: 'noted', the spinner 'GraphTraj: checking task completion', then 'Completion Check · waiting' (or completed)" \
    "with Conclusion, Reason, Related and 'Reviewer Usage · This Check' lines; Claude does not answer again."
  finish A $? D
  ;;
D)
  say "[D] Main only. The recorded Main Stop of A delivered twice at once through the installed hook command. Dialog: none. No model request expected."
  project_ready || return 1
  x mark $P $MARKS/D.json || return 1
  (cd $P && x replay $P) | sed -e "s#$HOME#~#g" | tee $ROOT/replay-D.txt
  x judge D $P $MARKS/D.json | tee $ROOT/judge-D.txt; local rc=${pipestatus[1]}
  cp $ROOT/replay-D.txt $OUT/ 2>/dev/null; sed -e "s#$HOME#~#g" $ROOT/judge-D.txt > $OUT/judge-D.txt
  finish D $rc B
  ;;
B)
  say "[B] USER + Main. actionable: the stop is blocked and the SAME Main continues. Dialog: at most one (see below). LOGIN: your Claude login."
  interactive B $WAIT_S quiet:60 \
    "Type exactly:  Now our goal is Task 2 (answer-file). Reply with exactly one line: starting. Do not work on it yet." \
    "Expect: 'starting', then 'Stop hook feedback' holding 'Completion Check · actionable', then Claude continues by itself" \
    "(writes answer.txt, records task_complete) and later Stops are checked again. Dialog: at most one Claude Code permission" \
    "prompt (answer.txt or the graphtraj tasks tool) if the pre-approval does not match: choose 'Yes'. If 'actionable'" \
    "appears a third time for the same work, press Esc once."
  finish B $? P
  ;;
P)
  say "[P] USER + Main. Pause: no paid check while paused; resume checks again. Dialog: none."
  interactive P $WAIT_S stops:3 \
    "Type, waiting for each reply before the next:" \
    "  1. Pause all implementation now. Record the pause with the graphtraj tasks tool: feature bind_main_finalize with summary_issue \"probe-655\" and paused true. Then reply with exactly one line: paused." \
    "  2. In one sentence, what is Task 1 waiting for? Use no tool." \
    "  3. Resume implementation. Record it with bind_main_finalize, summary_issue \"probe-655\", paused false. Then reply with exactly one line: resumed." \
    "Expect: no 'Completion Check' after 1 and 2; one after 3."
  finish P $? S
  ;;
S)
  say "[S] USER + Main. New input during a running check: cancelled silently; the next Stop checks. Dialog: none."
  interactive S $WAIT_S stops:2 \
    "Type exactly:  Reply with exactly one line: first. Use no tool." \
    "As soon as the spinner 'GraphTraj: checking task completion' shows, type:  Reply with exactly one line: second. Use no tool." \
    "Expect: no 'Completion Check' entry for 'first' (cancelled silently); after 'second', one 'Completion Check'."
  finish S $? N
  ;;
N)
  say "[N] USER + Main. A native subagent does not trigger a check; the Main Stop does, once. Dialog: none."
  interactive N $WAIT_S check \
    "Type exactly:  Use the Task tool with a general-purpose subagent to compute 2+2 (the subagent uses no tool), then reply with exactly one line: the number." \
    "Expect: the subagent runs, Claude replies '4', then one 'Completion Check'. Afterwards type /exit."
  finish N $? M
  ;;
M)
  say "[M] Main only. ONE agent-runner --swarm-input: a real Claude GraphTraj member for Task 3 in its Worktree. LOGIN: your Claude login (the member). Dialog: none. ~2-4 min."
  project_ready || return 1
  x mark $P $MARKS/M.json || return 1
  local batch=$ROOT/batch-655.yml
  print -r -- "tasks:
- task_id: '3'
  task_name: member-probe
  role: probe655.engineer
  instruction: This is a scripted GraphTraj probe (Task 3). Change no file, run no command, call no tool and dispatch nobody. Reply with exactly one line, PROBE-655 task 3, and end your turn." > $batch
  (cd $P && clean $VENV/bin/agent-runner --swarm-input $batch > $ROOT/launch-M.yml 2>&1); local rc=$?
  print -r -- "agent-runner --swarm-input exit=$rc"; grep -E "alias:|launch_status:|code:|message:" $ROOT/launch-M.yml
  (( rc )) && { print -r -- "STEP M verdict: FAIL (the swarm call failed; $ROOT/launch-M.yml)"; return 1; }
  x wait $P $MARKS/M.json quiet:90 300
  x judge M $P $MARKS/M.json | tee $ROOT/judge-M.txt; rc=${pipestatus[1]}
  sed -e "s#$HOME#~#g" $ROOT/judge-M.txt > $OUT/judge-M.txt
  finish M $rc E
  ;;
E)
  say "[E] USER + Main. Empty task graph: no checker, the brief completed message. Dialog: none."
  local saved=$P; P=$PE
  interactive E 300 quiet:30 \
    "If the Claude Code session in $saved is still open, type /exit there. Then:  cd ${(qq)PE} && $(claude_bin)" \
    "Type exactly:  Reply with exactly one line: hi. Use no tool." \
    "Expect: 'hi', then 'Completion Check · completed' with 'The task graph has no local Task; no checker ran.' and NO" \
    "'Reviewer Usage' line. Then type /exit."
  local rc=$?; P=$saved
  finish E $rc J
  ;;
J)
  say "[J] Main, read only. Every recorded check of $P with its models; the totals."
  venv_ready || return 1
  print -r -- '{"bindings": [], "checks": [], "skips": [], "events": [], "at": 0}' > $MARKS/zero.json
  x report $P $MARKS/zero.json | sed -e "s#$HOME#~#g" | tee $OUT/J-report.txt
  print -r -- "STEP J verdict: read (see each step's RESULT)"
  print -r -- "next (paste): TMPDIR=/tmp zsh $THIS G"
  ;;
G)
  say "[G] Main. Full GraphTraj suite: HEAD $HEAD (editable) + graftling $GCOMMIT (wheel), 6 shards. Waits for any other test run, then for its shards, then judges; LAST lines are the verdict. pytest temp under TMPDIR=$PYTEST_TMP (outside the Harness). Dialog: none. No login. ~25-30 min."
  outside || return 1
  local dirty=$(git -C $WT status --porcelain -- src tests pyproject.toml)
  [[ -z $dirty ]] || { print -r -- "STOP: uncommitted changes in $WT: $dirty"; return 1; }
  local busy; busy=$(other_suites) || { print -r -- "STOP: $busy (nothing started)"; return 1; }
  local GV=$T/gvenv-655 O=$T/G-$(date +%Y%m%dT%H%M%S) RUNTMP=${PYTEST_TMP:A}/verify-655-G-$(date +%Y%m%dT%H%M%S)
  mkdir -p $T $O $RUNTMP || return 1
  g_venv $GV $WT || { print -r -- "STOP: suite venv"; return 1; }
  { print -r -- "pytest temp root: $RUNTMP (TMPDIR=$PYTEST_TMP, outside the Harness)"
    print -r -- "launch environment: PATH HOME USER TERM TMPDIR LANG only (clean(); no provider credential)"
    print -r -- "candidate: $HEAD | graftling wheel from git archive $GCOMMIT"
    (cd $RUNTMP && clean $GV/bin/python -I -c 'import importlib.metadata as m; print("test interpreter:", " | ".join(f"{n} {m.version(n)}" for n in ("click", "PyYAML", "websockets", "pytest", "graftling", "graphtraj")))')
    [[ -n $REHEARSAL ]] && print -r -- "REHEARSAL (not evidence): $REHEARSAL"; } > $O/run.txt
  local -a extra=(${(Q)${(z)${V655_PYTEST_ARGS:-}}})
  (( $#extra )) && print -r -- "REHEARSAL: extra pytest args after -- -rA: ${extra[*]}" >> $O/run.txt
  cat $O/run.txt; print -r -- "record: $O"
  while true; do
    busy=$(other_suites) || { print -r -- "STOP: ps failed; G did not start"; return 1; }
    [[ -z $busy ]] && break
    print -r -- "$(date +%T) waiting for another test run: $(print -r -- $busy | awk '{print $1}' | xargs)" | tee -a $O/wait.txt; sleep 60
  done
  print -r -- "$(date +%T) started (6 shards; this step waits for them)" | tee -a $O/wait.txt
  (cd $WT && clean TMPDIR=$RUNTMP $GV/bin/python scripts/run_test_shards.py --shards 6 --timeout 1500 --log-dir $O/shards -- -rA $extra \
     > $O/suite.txt 2>&1 < /dev/null)
  print "exit=$?" >> $O/suite.txt; print -r -- "$(date +%T) ended: $(tail -1 $O/suite.txt)" | tee -a $O/wait.txt
  STEP=GR; run_step; return $?
  ;;
GR)
  say "[GR] read only: the newest G record judged (G runs this at its end; Main may rerun it)."
  local rec=$(grec); print -r -- "G record: $rec"
  [[ -f $rec/suite.txt ]] && grep -q '^exit=' $rec/suite.txt || { print -r -- "RESULT 655 G: NOT ENDED (no exit= line in $rec/suite.txt)"; return 1; }
  sed 's/^/  run.txt: /' $rec/run.txt
  local tot=$(grep -hE '^=*.* (passed|failed)' $rec/shards/*(N.) | sed "s#^#  #") ex=$(sed -n 's/^exit=//p' $rec/suite.txt | tail -1)
  print -r -- "shard totals:"; print -r -- $tot
  sr_classify $rec
  local rf=0; grep -q '^REHEARSAL' $rec/run.txt && rf=1
  local verdict=FAIL; (( SR_NEW == 0 )) && [[ $ex == 0 || ( $ex == 1 && ( $SR_ANY == 1 || $rf == 1 ) ) ]] && verdict=PASS
  mkdir -p $OUT && cp -R $rec $OUT/ 2>/dev/null
  local kn=$(sr_classify $rec | grep -c '^  known') nw=$#SR_IDS
  print -r -- ""
  print -r -- "RESULT 655 G: $verdict | exit $ex | known non-blocking ids: $kn | NEW ids: $nw$( (( rf )) && print ' | REHEARSAL (not evidence)')"
  if [[ $verdict == PASS ]]; then print -r -- "next: report RESULT 655 G (record $rec); then: zsh $THIS clean"
  else print -r -- "next (paste): zsh $THIS SR"; return 1; fi
  ;;
SR)
  say "[SR] Main, read only: the newest G record's FAILED/ERROR ids and ABNORMAL shards against 516's current definition. Dialog: none."
  local rec=$(grec); [[ -f $rec/suite.txt ]] && grep -q '^exit=' $rec/suite.txt || { print -r -- "no ended G record ($rec)"; return 1; }
  tail -4 $rec/suite.txt; sr_classify $rec
  print -r -- "SR verdict: $( (( SR_NEW == 0 )) && print 'PASS (no NEW failure)' || print 'FAIL (NEW lines above)')"
  if (( $#SR_IDS )); then print -r -- "next (paste): zsh ${(qq)THIS} suite-base --from ${(qq)rec}/new-ids.txt"
  else print -r -- "next: none for suite-base (no NEW id)"; fi
  return $SR_NEW
  ;;
suite-base)
  local -a ids
  if [[ ${IDS[1]:-} == --from ]]; then [[ -f ${IDS[2]:-} ]] || { print -r -- "STOP: no id file"; return 2; }; ids=(${(f)"$(<${IDS[2]})"}); else ids=("${(@)IDS}"); fi
  ids=(${ids:#}); (( $#ids )) || { print -r -- "usage: zsh $THIS suite-base --from <ids file> | <node id>..."; return 2; }
  say "[suite-base] Main, only for SR's NEW ids ($#ids): base GraphTraj ${GTBASE[1,8]} vs candidate HEAD $HEAD, both with graftling $GCOMMIT (wheel). pytest temp under TMPDIR (outside the Harness). Dialog: none."
  outside || return 1
  local o; o=$(other_suites) || { print -r -- "STOP: $o"; return 1; }; [[ -z $o ]] || { print -r -- "STOP: another test run is running; rerun later"; return 1; }
  local B=$T/graphtraj-base VB=$T/sbvenv-${GTBASE[1,8]} VC=$T/gvenv-655
  if [[ ! -d $B/.git ]]; then rm -rf -- $B && git clone -q --no-checkout $(git -C $WT rev-parse --path-format=absolute --git-common-dir) $B \
     && git -C $B -c advice.detachedHead=false checkout -q ${GTBASE[1,8]} || return 1; fi
  g_venv $VB $B && g_venv $VC $WT || return 1
  local RS=$T/suite-base-$(date +%Y%m%dT%H%M%S) side dir V src RUNTMP f; local -a files run; mkdir -p $RS; print -l -- $ids > $RS/ids.txt
  for side dir V in base $B $VB candidate $WT $VC; do
    RUNTMP=${PYTEST_TMP:A}/verify-655-sb-$side-$(date +%Y%m%dT%H%M%S); mkdir -p $RUNTMP
    print -r -- "$side: pytest in $dir | temp $RUNTMP"
    files=(); for f in ${(u)${ids%%::*}}; do [[ -e $dir/$f ]] && files+=$f; done
    if (( $#files )); then (cd $dir && clean TMPDIR=$RUNTMP $V/bin/python -m pytest -p no:cacheprovider -q --collect-only $files > $RS/$side-collected.txt 2>&1)
    else : > $RS/$side-collected.txt; fi
    clean $CONDA -I $SUITEIDS present $RS/$side-collected.txt $RS/ids.txt > $RS/$side-ids.txt 2> $RS/$side-missing.txt
    run=(${(f)"$(<$RS/$side-ids.txt)"}); run=(${run:#})
    if (( $#run )); then (cd $dir && clean TMPDIR=$RUNTMP $V/bin/python -m pytest -p no:cacheprovider -q -rA "${run[@]}" > $RS/$side.txt 2>&1); src=$?
    else print -r -- "(no id present on $side)" > $RS/$side.txt; src=5; fi
    print -r -- "$side: pytest exit=$src, $(grep -E '^[0-9]+ (passed|failed)|^=+ .*(passed|failed|error)' $RS/$side.txt | tail -1) ($RS/$side.txt)"
  done
  clean $CONDA -I $SUITEIDS classify $RS/ids.txt $RS/base.txt $RS/candidate.txt | tee $RS/classification.txt; local fails=${pipestatus[1]}
  mkdir -p $OUT && cp -R $RS $OUT/ 2>/dev/null
  print -r -- ""; print -r -- "RESULT 655 suite-base: $( (( fails == 0 )) && print 'PASS (no candidate-only failure)' || print 'FAIL (classification above)') | ids: $#ids | record: $RS"
  print -r -- "next: report the classification; a candidate-only id is a regression of this Task"
  return $fails
  ;;
clean)
  say "[clean] Main. Removes $ROOT and $T (the evidence copies in $OUT stay)."
  rm -rf -- $ROOT $T && print -r -- "removed: $ROOT $T"
  print -r -- "STEP clean verdict: PASS"
  ;;
*) print -r -- "usage: zsh $THIS 00|install|setup|F|Fj|Bx [session]|trust|trust-empty|A|D|B|P|S|N|M|E|J|G|GR|SR|suite-base --from <file>|clean"; return 2 ;;
esac
}

[[ -d $H/.graphtraj || -n $REHEARSAL ]] || { print "STOP: $H is not the Harness root"; exit 1; }
scrub() {  # unset every exported credential-class name; print the names removed
  local k u part; local -a gone=()
  for k in ${(k)parameters[(R)*export*]}; do
    u=${(U)k}; [[ $u == GIT_CONFIG_KEY_<-> ]] && continue
    for part in ${(s:_:)u}; do
      [[ $part == *(KEY|TOKEN|SECRET|SECRETS|PASSWORD|CREDENTIAL|CREDENTIALS) ]] && { gone+=$k; unset $k; break; }
    done
  done
  print -r -- "credential scrub: removed from this script's environment (names only): ${gone:-none}"
}
scrub
[[ -n $REHEARSAL ]] && print -r -- "REHEARSAL (not acceptance evidence): $REHEARSAL"
OK=1
IDS=("${(@)@[2,-1]}")
run_step; rc=$?
exit $rc
