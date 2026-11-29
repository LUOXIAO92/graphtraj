#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 661 Main-run steps: the default task_graph `current` view of a real Claude Code Main on a LOCAL COPY of this
# Harness's Task state. Candidate = this Worktree's HEAD (GraphTraj dev b14dd41a + 661) with graftling v0.12.0
# (84795a3, the version production runs), both as WHEELS in ROOT/venv. Modelled on scripts/verify-659/steps.zsh and
# the Claude Code pieces of scripts/verify-655 (isolated ROOT, offline wheels, deps copied read only from
# <Harness>/.venv-runtime, claude_isolation.py, project .mcp.json + the tasks tool pre-approved in the project's own
# .claude/settings.local.json, judging from Claude Code's native transcript). Production is only read. Nothing is
# pushed. README.md says what each step proves. Each step waits for its own work; its LAST lines are the verdict and
# the next command.
# ROOT is /private/tmp/graphtraj-661 (AGENTS.md /tmp/<name>-<id>), NOT under the Harness: Claude Code merges the
# .mcp.json, instructions and skills of parent directories. 00 proves no ancestor of the project holds .mcp.json,
# CLAUDE.md, CLAUDE.local.md, AGENTS.md or .claude. The state copy stays only in ROOT; clean removes it.
# Run one step at a time:  zsh <this file> <STEP>     order: 00, install, setup, trust, C, [Cj], F, G, clean
#   00      Main. ROOT absent; zsh; HEAD, base b14dd41a, graftling v0.12.0; no uncommitted change; TMPDIR outside
#           the Harness; ancestors isolated; `claude --version`; ONE one-line `claude -p` (no MCP, no tool) names
#           its model and login. LOGIN: your Claude login. Dialog: none. ~30 s.
#   install Main. ROOT/venv: HEAD + graftling v0.12.0 WHEELS, offline. No login. Dialog: none. ~1 min.
#   setup   Main. ROOT/proj through public `graphtraj setup`; then the LOCAL COPY of this Harness's Task state
#           (task.yml + definitions per Task, the Worldline; no realhost/traces/teams, no task-index.json) as that
#           project's state; prints the copy's Task count = the Harness count read at copy time; project .mcp.json
#           (graphtraj -> ROOT/venv/bin/graphtraj-mcp), tasks tool pre-approved, isolation settings. No login.
#           Dialog: none. <1 min.
#   trust   USER. ONE dialog: folder trust for ROOT/proj ('Yes, proceed'); then /exit. No login beyond yours.
#   C       USER starts Claude Code in ROOT/proj and types ONE line (task_graph {"view":"current","details":["660"]});
#           the step waits (bounded) and judges from the native transcript. LOGIN: your Claude login. Dialog: none.
#           ~1-3 min, one small model turn. A call is a tool_use in a main-chain 'assistant' record timed after
#           the step's mark; its result is the tool_result in a 'user' record. Other record types that repeat it
#           (api-request-blob, last-prompt, ...) are only counted in a FACT line.
#   Cj      Main, read only (correction 2). Re-judges C's RETAINED mark (ROOT/marks/C.mark, never rewritten)
#           against the transcript with this HEAD's judge; writes judge-C.txt and C-document.json into realhost
#           as C does (an earlier judge-C.txt is kept aside). The USER types nothing: the C call already in the
#           open session is judged. Refuses without the mark or when ROOT/venv's src differs from HEAD.
#           No login. Dialog: none. <10 s.
# SEQUENCE AFTER CORRECTION 2 (C already typed on 14417762; src unchanged): Cj, then F (the USER types F's line
#           in the SAME open session), then G, clean. 00, install, setup, trust and C are not repeated.
#   F       USER types ONE line in the same session (task_graph {"view":"full"}); the step judges that it holds
#           every Task of the copy (reading the file Claude Code saves an over-limit result to). LOGIN: your Claude
#           login. Dialog: none. ~1-3 min.
#   G       Main. Full GraphTraj suite (HEAD editable + graftling v0.12.0 wheel, 6 shards) under TMPDIR outside
#           the Harness; waits for other test runs and its shards; LAST lines are the verdict. ~25-30 min.
#   GR / SR / suite-base   as in 655 (failures classified against Task 516's CURRENT definition).
#   clean   Main. Removes ROOT (with the state copy) and the suite venvs and records in $T. Dialog: none.
# Credentials: before any step every exported credential-class variable is unset and its NAME printed; processes
# the steps start get an ALLOWLIST environment (clean(): PATH HOME USER TERM TMPDIR LANG). The interactive Claude
# Code is the USER's own Terminal.
# Rehearsal only (Engineer; Main leaves all unset): V661_ROOT, V661_T, V661_OUT, V661_CLAUDE (a stand-in),
# V661_CLAUDE_HOME (where the stand-in writes transcripts), V661_DEPS, V661_PYTEST_ARGS, V661_NO_PS=1, V661_WAIT_S.
# A run with any set prints REHEARSAL and is not evidence.
# No zsh special parameter name is used as a variable (path, status, argv, prompt, reply, match, ...).
emulate -L zsh
setopt pipe_fail no_unset extended_glob no_bg_nice
WT=$(git -C ${0:A:h} rev-parse --show-toplevel)    # this Task Worktree
H=${WT:h:h:h:h}                                     # <Harness>/.graphtraj/core/worktrees/<name> -> <Harness>
THIS=${0:A}
SD=${0:A:h}
STEP=${1:-}
TASKDIR=661-task-graph-current-view-folds-root-history
GREPO=$H/graftling                                  # read only
GCOMMIT=84795a34af07b1ea62972cda3676b41b48bb5e48    # graftling tag v0.12.0 (production runs it)
GVERSION=0.12.0
GTBASE=b14dd41a58f0e298cbd005b945992ee3b2f76291    # GraphTraj dev with 660, this Task's base
HEAD=$(git -C $WT rev-parse HEAD)
RTSP=$H/.venv-runtime/lib/python3.13/site-packages  # read only: deps are copied from here
DEPS=(${=${V661_DEPS:-$RTSP}})
CONDA=$HOME/miniconda3/bin/python3.13               # builds the wheels and venvs; runs the helpers with -I
ROOT=${V661_ROOT:-/private/tmp/graphtraj-661}      # isolated project, venv and state copy (outside the Harness)
T=${V661_T:-$H/tmp/661}                             # suite venvs and records
OUT=${V661_OUT:-$H/.graphtraj/core/state/tasks/$TASKDIR/realhost}
SOURCE_STATE=$H/.graphtraj/core/state               # read only: copied into ROOT/proj by setup
P=$ROOT/proj
VENV=$ROOT/venv
MARKS=$ROOT/marks
CLAUDE_HOME=${V661_CLAUDE_HOME:-$HOME/.claude}      # Claude Code's native transcripts (read only)
X661=$SD/x661.py
ISO=$WT/scripts/verify-common/claude_isolation.py
SUITEIDS=$WT/scripts/verify-581/suiteids.py
D516=$H/.graphtraj/core/state/tasks/516-low-priority-flaky-tests
PYTEST_TMP=${TMPDIR:-/tmp}
BASEPATH=/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin
WAIT_S=${V661_WAIT_S:-900}
PIP=(-q --disable-pip-version-check --no-cache-dir --no-index --no-deps --no-build-isolation)
REHEARSAL=$(print -r -- ${(k)parameters[(I)V661_*]})
LINE_C='Call the graphtraj tasks tool once with action "execute", feature "task_graph" and arguments {"view":"current","details":["660"]} passed inline (no arguments file). Use no other tool except loading that tool. Then answer in one short line: how many tasks it listed and whether the result was shown inline.'
LINE_F='Call the graphtraj tasks tool once with action "execute", feature "task_graph" and arguments {"view":"full"} passed inline (no arguments file). Use no other tool except loading that tool, and do not open any file the result is saved to. Then answer in one short line: done.'

say()  { print -r -- "== $*"; }
pass() { print -r -- "PASS: $*"; }
fail() { print -r -- "FAIL: $*"; OK=0; }
need() { [[ -e $1 ]] || { print -r -- "STOP: $1 missing; run: zsh $THIS $2"; return 1; } }
clean() { env -i PATH=$VENV/bin:$HOME/.local/bin:$BASEPATH HOME=$HOME USER=${USER:-user} TERM=${TERM:-xterm} \
            TMPDIR=$PYTEST_TMP LANG=en_US.UTF-8 "$@"; }
claude_bin() {  # the user's Claude CLI (absolute); V661_CLAUDE only in a rehearsal (a stand-in)
  local c=${V661_CLAUDE:-$HOME/.local/bin/claude}; [[ -x $c ]] || c=$(command -v claude 2>/dev/null)
  print -r -- ${c:-NOT-FOUND}
}
x() { clean $VENV/bin/python -I $X661 "$@"; }       # helpers run under the candidate venv (PyYAML)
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
graftling_wheel() {  # $1 dir: graftling v0.12.0 built offline from git archive into $1/wheels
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
    [[ ${V661_NO_PS:-} == 1 ]] && { print -u2 -r -- "REHEARSAL: ps cannot list processes here; other-run check skipped (V661_NO_PS=1)"; return 0; }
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
g_venv() {  # $1 venv, $2 checkout: graftling v0.12.0 WHEEL + the checkout editable (the suite needs its metadata)
  local V=$1 S=$1-src
  [[ $(cat $V/installed 2>/dev/null) == "$GCOMMIT $2 $(git -C $2 rev-parse HEAD)" ]] && { print -r -- "reusing $V"; return 0; }
  rm -rf -- $V $S && mkdir -p $S || return 1
  graftling_wheel $S || return 1
  clean $CONDA -m venv --system-site-packages $V && copy_deps $V || return 1
  clean $V/bin/python -m pip install $PIP $S/wheels/graftling-*.whl && clean $V/bin/python -m pip install $PIP -e $2 > /dev/null || return 1
  print -r -- "$GCOMMIT $2 $(git -C $2 rev-parse HEAD)" > $V/installed
}
interactive() {  # $1 step (C or F): marks, prints the USER's line, waits, judges, keeps the evidence
  local step=$1 line=$2 rc
  venv_ready && need $P/.mcp.json setup && need $MARKS setup || return 1
  x mark $MARKS/$step.mark || return 1
  print -r -- "USER: in the Claude Code Main in $P (start it if none is open; the trust step must have run):"
  print -r -- "  cd ${(qq)P} && $(claude_bin)"
  print -r -- "Then type exactly this ONE line and press Enter:"
  print -r -- ""
  print -r -- "$line"
  print -r -- ""
  print -r -- "Dialog: none expected (the graphtraj MCP entry and the tasks tool are pre-approved in the project's own"
  print -r -- "settings). Any dialog: press Esc and tell Main its title. Type nothing else until this step ends."
  print -r -- "This step waits up to $WAIT_S s for the call, its result and the answer in Claude Code's native transcript."
  x wait $CLAUDE_HOME $P $MARKS/$step.mark $step $WAIT_S
  judge_step $step
}
judge_step() {  # $1 step (C or F): judge the transcript against $MARKS/<step>.mark; keep the evidence in $OUT
  local step=$1 rc f; local -a kept
  rm -rf -- $ROOT/judge-$step && mkdir -p $ROOT/judge-$step || return 1
  x judge $step $CLAUDE_HOME $P $MARKS/$step.mark $ROOT/judge-$step | tee $ROOT/judge-$step.txt; rc=${pipestatus[1]}
  mkdir -p $OUT && sed -e "s#$HOME#~#g" $ROOT/judge-$step.txt > $OUT/judge-$step.txt || return 1
  kept=($ROOT/judge-$step/*(N.))
  (( $#kept )) && cp $kept $OUT/
  [[ -n $REHEARSAL ]] && print -r -- "REHEARSAL (stand-in records, not evidence): $REHEARSAL" >> $OUT/judge-$step.txt
  return $rc
}
finish() {  # $1 step, $2 rc, $3 next command
  print -r -- "STEP $1 verdict: $( (( $2 == 0 )) && print PASS || print FAIL)"
  (( $2 == 0 )) && print -r -- "next (paste): $3" || print -r -- "next: report the FAIL lines above"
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
  git -C $WT merge-base --is-ancestor $GTBASE $HEAD && pass "base GraphTraj ${GTBASE[1,8]} is an ancestor of HEAD" || fail "base ${GTBASE[1,8]} is not an ancestor of HEAD"
  git -C $GREPO cat-file -e "$GCOMMIT^{commit}" 2>/dev/null && pass "graftling v$GVERSION $GCOMMIT present in $GREPO (wheel source)" || fail "graftling $GCOMMIT missing in $GREPO"
  local dirty=$(git -C $WT status --porcelain -- src tests pyproject.toml $THIS $X661)
  [[ -z $dirty ]] && pass "no uncommitted change in src, tests, pyproject.toml, steps.zsh, x661.py" || fail "uncommitted changes: $dirty"
  outside && pass "TMPDIR=$PYTEST_TMP is outside the Harness $H" || OK=0
  [[ ${ROOT:A} != ${H:A}(|/*) ]] && pass "ROOT $ROOT is outside the Harness" || fail "ROOT $ROOT is inside the Harness"
  mkdir -p $P && clean $CONDA -I $X661 parents $P && pass "no ancestor of $P holds Claude Code instructions, MCP or .claude" \
    || fail "an ancestor of $P holds Claude Code material (above): Claude Code would merge it"
  rmdir $P 2>/dev/null
  local m s d; for m in click yaml websockets; do s=0; for d in $DEPS; do [[ -d $d/$m ]] && s=1; done
    (( s )) && pass "$m present in ${DEPS[*]}" || fail "$m missing in ${DEPS[*]}"; done
  [[ -x $CONDA ]] && pass "$CONDA: $($CONDA --version 2>&1)" || fail "$CONDA missing"
  local C=$(claude_bin)
  [[ -x $C ]] && pass "claude: $C ($(clean $C --version 2>&1 | head -1))" || fail "no Claude CLI at ~/.local/bin/claude or on PATH"
  (cd $ROOT && clean /usr/bin/perl -e 'alarm shift; exec @ARGV' 180 $C -p --output-format stream-json --verbose --strict-mcp-config \
     <<< 'Reply in one line: the exact model id you run as, and whether you are signed in with a Claude account or an API key. Use no tool.' \
     > $ROOT/pre-stream.jsonl 2> $ROOT/pre-stderr.txt); print -r -- "claude -p exit=$?"
  clean $CONDA -I $X661 init $ROOT/pre-stream.jsonl && pass "the Claude host answered (model and login above)" \
    || fail "no answer from claude -p; stderr: $(head -c 300 $ROOT/pre-stderr.txt)"
  clean $CONDA -I $X661 init $ROOT/pre-stream.jsonl | sed -e "s#$HOME#~#g" > $OUT/00-claude-p.txt
  [[ -n $REHEARSAL ]] && print -r -- "REHEARSAL (stand-in, not evidence): $REHEARSAL" >> $OUT/00-claude-p.txt
  print -r -- "writes: $ROOT and $OUT only. dialog: none."
  finish 00 $(( ! OK )) "zsh $THIS install"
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
sys.exit(0 if ok and graftling.__version__ == sys.argv[2] and Path(graftling.__file__).resolve().is_relative_to(site) else 1)' $VENV $GVERSION) \
    && pass "venv imports graphtraj $HEAD (wheel) and graftling $GVERSION (wheel)" || fail "venv does not import both wheels"
  grep -q '"history"' $VENV/lib/python3.13/site-packages/graphtraj/graph/task_graph.py \
    && pass "installed GraphTraj has 661's history item" || fail "installed graphtraj/graph/task_graph.py lacks 661's history item"
  [[ -x $VENV/bin/graphtraj-mcp ]] && pass "$VENV/bin/graphtraj-mcp" || fail "$VENV/bin/graphtraj-mcp missing"
  print -r -- "writes: $VENV and $S only. dialog: none."
  finish install $(( ! OK )) "zsh $THIS setup"
  ;;
setup)
  say "[setup] Main. $P via public graphtraj setup; LOCAL COPY of the Harness Task state as its state; MCP entry. Dialog: none. No login."
  OK=1
  venv_ready || return 1
  [[ -e $P ]] && { print -r -- "STOP: $P exists (an earlier setup). Start over: rm -rf ${(qq)ROOT} && zsh $THIS 00"; return 1; }
  mkdir -p $P && (cd $P && git init -q -b main && print -r -- "# 661 isolated project" > README.md && git add README.md \
     && git -c user.name=661 -c user.email=661@invalid commit -qm "Initial source") || return 1
  print y | (cd $P && clean $VENV/bin/graphtraj setup 2>&1 | tail -1)
  [[ -f $P/.graphtraj/config.yml ]] && pass "graphtraj setup created $P/.graphtraj" || fail "graphtraj setup made no $P/.graphtraj"
  local st=$P/.graphtraj/state
  [[ -d $st && -z $(print -l $st/*(DN)) ]] && rmdir $st && pass "setup's empty state directory replaced by the copy" \
    || { fail "setup's state directory $st is not empty; not overwritten"; return 1; }
  clean $VENV/bin/python -I $X661 copy-state $SOURCE_STATE $st | sed -e "s#$HOME#~#g" | tee $ROOT/copy.txt
  (( ${pipestatus[1]} == 0 )) && pass "state copied; the copy's Task count equals the Harness count at copy time" || fail "state copy incomplete (above)"
  x expect $st | tee $ROOT/expect.txt
  (cd $P && clean $VENV/bin/graphtraj task graph --view full > $ROOT/full.yml 2> $ROOT/full-stderr.txt) \
    && pass "the copy reads through the public CLI ($(grep -c '^- task_id:' $ROOT/full.yml) Tasks in view full; index rebuilt)" \
    || fail "graphtraj task graph --view full failed: $(head -c 300 $ROOT/full-stderr.txt)"
  x mcp $P $VENV/bin/graphtraj-mcp && pass "project .mcp.json and pre-approval written" || fail "MCP entry not written"
  clean $CONDA -I $ISO settings $H $P || OK=0
  mkdir -p $MARKS $OUT && { sed -e "s#$HOME#~#g" $ROOT/copy.txt; cat $ROOT/expect.txt; } > $OUT/setup.txt
  [[ -n $REHEARSAL ]] && print -r -- "REHEARSAL (not evidence): $REHEARSAL" >> $OUT/setup.txt
  print -r -- "The copy stays only in $P/.graphtraj/state; clean removes it."
  print -r -- "writes: $ROOT and $OUT only. dialog: none."
  finish setup $(( ! OK )) "zsh $THIS trust"
  ;;
trust)
  say "[trust] USER, once for $P (Main cannot: it needs a terminal and a dialog). In a plain macOS Terminal:"
  print -r -- "  cd ${(qq)P} && $(claude_bin)"
  print -r -- "ONE dialog: 'Do you trust the files in this folder?' naming $P. Choose 'Yes, proceed'."
  print -r -- "(The project's graphtraj MCP entry is pre-approved in its own settings.local.json; no MCP dialog is expected."
  print -r -- " Any other dialog: press Esc and tell Main its title.) Then type /exit and press Enter. Send no message."
  print -r -- "STEP trust verdict: instructions printed (nothing was run)"
  print -r -- "next (paste): zsh $THIS C"
  ;;
C)
  say "[C] USER + Main. Default current view through the real MCP entry: size, ids, coarse nodes, history item. LOGIN: your Claude login. Dialog: none."
  interactive C $LINE_C
  finish C $? "zsh $THIS F"
  ;;
Cj)
  say "[Cj] Main, read only. Re-judges C's RETAINED mark ($MARKS/C.mark) against the native transcript with this HEAD's judge: the C call already in the open session; the USER types nothing. No model request. Dialog: none. <10 s."
  venv_ready || return 1
  [[ -s $MARKS/C.mark ]] || { print -r -- "STOP: $MARKS/C.mark is missing: no C to re-judge (run: zsh $THIS C)"; return 1; }
  print -r -- "C's mark: $(date -r ${$(<$MARKS/C.mark)%.*} '+%Y-%m-%d %H:%M:%S') (kept; Cj never rewrites it)"
  if [[ -e $OUT/judge-C.txt ]]; then  # the earlier judgement stays as evidence
    local aside=$OUT/judge-C-before-Cj-$(date +%Y%m%dT%H%M%S).txt
    mv $OUT/judge-C.txt $aside && print -r -- "earlier judgement kept as $aside"
  fi
  judge_step C
  finish Cj $? "zsh $THIS F   (then type F's line in the SAME open Claude Code session)"
  ;;
F)
  say "[F] USER + Main. view full through the real MCP entry holds every Task of the copy. LOGIN: your Claude login. Dialog: none."
  interactive F $LINE_F
  finish F $? "TMPDIR=/tmp zsh $THIS G"
  ;;
G)
  say "[G] Main. Full GraphTraj suite: HEAD $HEAD (editable) + graftling $GCOMMIT (wheel), 6 shards. Waits for any other test run, then for its shards, then judges; LAST lines are the verdict. pytest temp under TMPDIR=$PYTEST_TMP (outside the Harness). Dialog: none. No login. ~25-30 min."
  outside || return 1
  local dirty=$(git -C $WT status --porcelain -- src tests pyproject.toml)
  [[ -z $dirty ]] || { print -r -- "STOP: uncommitted changes in $WT: $dirty"; return 1; }
  local busy; busy=$(other_suites) || { print -r -- "STOP: $busy (nothing started)"; return 1; }
  local GV=$T/gvenv-661 O=$T/G-$(date +%Y%m%dT%H%M%S) RUNTMP=${PYTEST_TMP:A}/verify-661-G-$(date +%Y%m%dT%H%M%S)
  mkdir -p $T $O $RUNTMP || return 1
  g_venv $GV $WT || { print -r -- "STOP: suite venv"; return 1; }
  { print -r -- "pytest temp root: $RUNTMP (TMPDIR=$PYTEST_TMP, outside the Harness)"
    print -r -- "launch environment: PATH HOME USER TERM TMPDIR LANG only (clean(); no provider credential)"
    print -r -- "candidate: $HEAD | graftling wheel from git archive $GCOMMIT (v$GVERSION)"
    (cd $RUNTMP && clean $GV/bin/python -I -c 'import importlib.metadata as m; print("test interpreter:", " | ".join(f"{n} {m.version(n)}" for n in ("click", "PyYAML", "websockets", "pytest", "graftling", "graphtraj")))')
    [[ -n $REHEARSAL ]] && print -r -- "REHEARSAL (not evidence): $REHEARSAL"; } > $O/run.txt
  local -a extra=(${(Q)${(z)${V661_PYTEST_ARGS:-}}})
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
  [[ -f $rec/suite.txt ]] && grep -q '^exit=' $rec/suite.txt || { print -r -- "RESULT 661 G: NOT ENDED (no exit= line in $rec/suite.txt)"; return 1; }
  sed 's/^/  run.txt: /' $rec/run.txt
  local tot=$(grep -hE '^=*.* (passed|failed)' $rec/shards/*(N.) | sed "s#^#  #") ex=$(sed -n 's/^exit=//p' $rec/suite.txt | tail -1)
  print -r -- "shard totals:"; print -r -- $tot
  sr_classify $rec
  local rf=0; grep -q '^REHEARSAL' $rec/run.txt && rf=1
  local verdict=FAIL; (( SR_NEW == 0 )) && [[ $ex == 0 || ( $ex == 1 && ( $SR_ANY == 1 || $rf == 1 ) ) ]] && verdict=PASS
  mkdir -p $OUT && cp -R $rec $OUT/ 2>/dev/null
  local kn=$(sr_classify $rec | grep -c '^  known') nw=$#SR_IDS
  print -r -- ""
  print -r -- "RESULT 661 G: $verdict | exit $ex | known non-blocking ids: $kn | NEW ids: $nw$( (( rf )) && print ' | REHEARSAL (not evidence)')"
  if [[ $verdict == PASS ]]; then print -r -- "next: report RESULT 661 G (record $rec); then: zsh $THIS clean"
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
  local B=$T/graphtraj-base VB=$T/sbvenv-${GTBASE[1,8]} VC=$T/gvenv-661
  if [[ ! -d $B/.git ]]; then rm -rf -- $B && git clone -q --no-checkout $(git -C $WT rev-parse --path-format=absolute --git-common-dir) $B \
     && git -C $B -c advice.detachedHead=false checkout -q ${GTBASE[1,8]} || return 1; fi
  g_venv $VB $B && g_venv $VC $WT || return 1
  local RS=$T/suite-base-$(date +%Y%m%dT%H%M%S) side dir V src RUNTMP f; local -a files run; mkdir -p $RS; print -l -- $ids > $RS/ids.txt
  for side dir V in base $B $VB candidate $WT $VC; do
    RUNTMP=${PYTEST_TMP:A}/verify-661-sb-$side-$(date +%Y%m%dT%H%M%S); mkdir -p $RUNTMP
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
  print -r -- ""; print -r -- "RESULT 661 suite-base: $( (( fails == 0 )) && print 'PASS (no candidate-only failure)' || print 'FAIL (classification above)') | ids: $#ids | record: $RS"
  print -r -- "next: report the classification; a candidate-only id is a regression of this Task"
  return $fails
  ;;
clean)
  say "[clean] Main. Removes $ROOT (venv, project and its state copy) and $T (suite venvs and records); the evidence in $OUT stays."
  [[ -e $P/.mcp.json ]] && print -r -- "(type /exit in any Claude Code session still open in $P first)"
  rm -rf -- $ROOT $T && print -r -- "removed: $ROOT $T"
  [[ ! -e $ROOT && ! -e $T ]] && print -r -- "STEP clean verdict: PASS" || { print -r -- "STEP clean verdict: FAIL (left: $(ls -d $ROOT $T 2>/dev/null))"; return 1; }
  print -r -- "next: report the step results to the Leader"
  ;;
*) print -r -- "usage: zsh $THIS 00|install|setup|trust|C|Cj|F|G|GR|SR|suite-base --from <file>|clean"; return 2 ;;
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
