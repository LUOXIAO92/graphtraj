#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 680 stage 2 steps: release graftling V (the user chose 0.14.0, user-decision 20261201T204025.220907+0900; its
# compatible/incompatible marking is NOT recorded yet: prep takes it as an argument and refuses one that graftling's
# PUBLIC_API.md section 7 does not record) and adopt it with GraphTraj dev (683 + 681 + 679, plus Stage 2's pyproject
# change graftling>=0.14.0,<0.15, committed only after scripts/verify-680's judge PASS) into this Harness's
# production: <Harness>/.venv-runtime, <Harness>/.agents/plugins/graphtraj/ (refreshed by the product's own
# configuration --write, now with the Stop completion-check hook), the managed Sidecar of this project in the user's
# ~/.gemini/config, the LOCAL lightweight checker override in <Harness>/.graphtraj/antigravity-host/config.json
# ("checker": {"model", "reasoning_effort"}, 681's field names; values only from ADOPT680_CHECK_MODEL and
# ADOPT680_CHECK_LEVEL at run time, never committed) and task_graph.exempt_tasks ["516"] in
# <Harness>/.graphtraj/core/config.yml. Nothing here starts agy, agentapi, the Sidecar or Antigravity, and no step
# tags, pushes or merges by itself: prep prints those commands for Main to run after the user confirms.
# Run one step at a time:  zsh <this file> <STEP> <V> ...     ONE ordered list:
#   00 V -> prep V <compatible|incompatible> -> [user confirms; Main runs the printed merge/tag/push] -> W V
#   -> T V (Main starts it as a Runtime background command) -> P V -> [Main exits] USER: I V -> USER resumes Main
#   -> done V.   Rollback: R (the USER, after Main exits), from the backup's own copy: zsh <Harness>/tmp/680/backup/tools/steps.zsh R
# Each step prints who runs it and its one dialog (none in every step), its CHECK lines, its verdict and, LAST, the
# ready-to-paste next command with real values. P, I and done need the checker model and level: from
# ADOPT680_CHECK_MODEL / ADOPT680_CHECK_LEVEL when exported, else from <Harness>/tmp/680/run-values.env (written once by
# `zsh scripts/verify-680/steps.zsh values`; mode 600, outside Git). Never printed.
#   00 V    Main, read only. zsh; TMPDIR outside the Harness; V is x.y.z >= 0.14.0; graftling dev checkout at or after
#           cda8049f (678 + 682 + 680's member hook fix, merged into dev first), clean, main an ancestor of dev, no tag vV; GraphTraj TARGET = this Worktree's HEAD,
#           a descendant of d2428689 (683 + 681 + 679), clean; pyproject's graftling requirement admits V and excludes
#           the published 0.13.1 (STOP otherwise, printing the one-line change for Stage 2 to commit after the verify
#           PASS); the marking FACTS for the user's decision (removed public names, CHANGELOG sections, section 7);
#           production's versions (information); <Harness>/tmp/680/backup absent. Writes only <Harness>/tmp/680/raw/.
#   prep V M  Main. In the graftling dev checkout: STOP unless PUBLIC_API.md section 7 records "- V is M"; then
#           __version__, the three bundled manifests = V and CHANGELOG "## Unreleased" -> "## V (M)", one commit on
#           dev. Prints, for Main to run only after the user confirms the release: fast-forward main, tag vV, push.
#   W V     Main. Wheels into <Harness>/tmp/680/wheels-V from `git archive vV` and `git archive TARGET`; SHA256SUMS.
#   T V     Main, as a Runtime background command; this process waits for every shard. Full suite of TARGET with the
#           vV wheel, pytest temp under TMPDIR=${TMPDIR:-/tmp} (outside the Harness; checked); FAILED/ERROR ids
#           classified against Task 516's CURRENT definition only (its task.yml current_definition). ~25-30 min.
#   P V     Main, scratch only. The new product's configuration --write and the checker override and exempt_tasks in
#           a scratch copy of production; mapped back, that is the prediction <Harness>/tmp/680/predict that I must
#           reproduce. Lists UNCHANGED/CHANGED/NEW (the hooks.json change is the new Stop hook).
#   I V     THE USER, in a normal Terminal, after Main exited, no agy running. Backup to <Harness>/tmp/680/backup
#           (venv, plugin/host/config files, ~/.gemini/config/config.json, this project's Sidecar, R's tools); ONE pip
#           install of both wheels; Antigravity configuration --write (with the managed Sidecar); the local checker
#           override; exempt_tasks ["516"]; doctor; pip check; every written file equals P's prediction. One Enter.
#   done V  Main (resumed), read only: production versions and sources, the antigravity child driver (graftling's
#           AntigravityDriver/antigravity_child_driver, GraphTraj's role mapping) and the Stop hook importable, the
#           checker override held, 683's default worldline_read answered as a bounded slice through graphtraj-mcp,
#           doctor, the public CLI and MCP entry, the Sidecar, files still equal the prediction, the backup kept.
#   R       THE USER, after Main exited: restores everything I changed from the backup (the replaced files go to
#           after-install-<time>).
# Never touched: <Harness>/tmp/662/backup, <Harness>/tmp/676/backup and any other backup; nothing is pruned.
# Credentials: every started process gets an ALLOWLIST environment (clean(): HOME USER PATH TERM TMPDIR LANG);
# cred_guard STOPs on a credential-like name (names only).
# Rehearsal only (Engineer; Main leaves them unset): ADOPT680_H, ADOPT680_WT, ADOPT680_G, ADOPT680_GM, ADOPT680_STUB,
# ADOPT680_HOME (a scratch HOME: its .gemini/config stands for the user's), ADOPT680_PYTEST_ARGS, ADOPT680_SHARDS.
emulate -L zsh
setopt pipe_fail no_unset no_bg_nice extended_glob
THIS=${0:A}
SD=${0:A:h}
if [[ -f $SD/HARNESS ]]; then H0=$(<$SD/HARNESS) WT0=$(<$SD/WORKTREE)   # R from the backup's own copy
else WT0=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel 2>/dev/null); H0=${WT0:h:h:h:h}; fi
H=${ADOPT680_H:-$H0}
WT=${ADOPT680_WT:-$WT0}
G=${ADOPT680_G:-$H0/.graphtraj/core/worktrees/graftling-dev}   # graftling dev checkout (integration)
GM=${ADOPT680_GM:-$H0/graftling}                               # graftling main checkout (same repository)
UHOME=${ADOPT680_HOME:-$HOME}
GEM=$UHOME/.gemini/config                                      # Antigravity's user configuration (the product's default)
STEP=${1:-}
V=${2:-}
VMIN=0.14.0                                                    # V is a parameter: the user chose 0.14.0
path=($HOME/.local/bin /opt/homebrew/bin /usr/local/bin $path)
[[ -n ${ADOPT680_STUB:-} ]] && path=($ADOPT680_STUB $path)
CONDA=$HOME/miniconda3/bin/python3.13
GBASE=cda8049fa380b0b438e52d586f3ae86c6b559d1c     # graftling agent/680-member-hook: 678 + 682 + the member hook fix
                                                   # (680); 00 needs dev to contain it (Main/the user merge it first)
TBASE=d2428689                                     # GraphTraj dev with 683 + 681 + 679
# The marking is the user's decision and is not recorded for 0.14.0 yet: prep takes it as its argument and a680's
# release refuses it unless graftling's PUBLIC_API.md section 7 already records "- V is <marking>".
MARKING=${3:-}
# The user's decisions (Worldline user-decision 20261201T213421.240565+0900): 0.14.0 is INCOMPATIBLE; the member hook
# fix cda8049f (graftling agent/680-member-hook) is merged into dev and released in 0.14.0. prep refuses any other marking.
DECISION_EVENT=20261201T213421.240565+0900
DECIDED=(0.14.0:incompatible)
decided() { local e; for e in $DECIDED; do [[ ${e%%:*} == $1 ]] && { print -r -- ${e#*:}; return 0; }; done; return 1; }
RECORD_TEXT=" and raises the minor version, by the user's decision of 2026-12-01 (Worldline
  user-decision $DECISION_EVENT): \`antigravity\` is a child Runtime (678, 682), so 657's documented
  refusal of \`antigravity\` as a child (\`unsupported-runtime\`, \`invalid-config\`) is withdrawn, which changes
  observable behaviour; a managed child's own agy no longer has its tools denied by the workspace hook (680).
  A GraphTraj on 0.14.x keeps \`graftling>=0.14.0,<0.15\`."
# The checker values: ADOPT680_CHECK_MODEL / ADOPT680_CHECK_LEVEL when exported, else V680_CHECK_MODEL / V680_CHECK_LEVEL
# from the untracked values file scripts/verify-680's `values` step wrote (mode 600; read, never sourced or printed).
VALS=${ADOPT680_VALUES:-$H0/tmp/680/run-values.env}
RV_MODEL= RV_LEVEL=
if [[ -f $VALS ]]; then while IFS= read -r line; do case ${line%%=*} in V680_CHECK_MODEL) RV_MODEL=${line#*=};; V680_CHECK_LEVEL) RV_LEVEL=${line#*=};; esac; done < $VALS; fi
CHECK_MODEL=${ADOPT680_CHECK_MODEL:-$RV_MODEL} CHECK_LEVEL=${ADOPT680_CHECK_LEVEL:-$RV_LEVEL}
need_checker() { [[ -n $CHECK_MODEL && -n $CHECK_LEVEL ]] || { print -r -- "STOP: no checker model and level: neither ADOPT680_CHECK_MODEL/ADOPT680_CHECK_LEVEL exported nor V680_CHECK_MODEL/V680_CHECK_LEVEL in $VALS (write it with: zsh $WT0/scripts/verify-680/steps.zsh values); nothing changed"; exit 2; }
  print -r -- "  checker values from $([[ -n ${ADOPT680_CHECK_MODEL:-} ]] && print -r -- 'the environment' || print -r -- "$VALS (mode $(stat -f %Lp $VALS))") (not printed)"; }
HCONF=.graphtraj/antigravity-host/config.json
RT=$H/.venv-runtime
SCR=$H/tmp/680
RAW=$SCR/raw
BK=$SCR/backup
PRED=$SCR/predict
PLUG=.agents/plugins/graphtraj
AGFILES=($PLUG/plugin.json $PLUG/mcp_config.json $PLUG/hooks.json $PLUG/register_agentapi.py .graphtraj/antigravity-host/config.json)
CONFIG=.graphtraj/core/config.yml                   # the product reads .graphtraj/core/config.yml when it exists, else .graphtraj/config.yml
[[ -e $H/$CONFIG ]] || CONFIG=.graphtraj/config.yml
D516=$H0/.graphtraj/core/state/tasks/516-low-priority-flaky-tests   # read only, from this Harness's own state

next() { print -- "\n==> next (paste as is): $*"; }
say()  { print -- "\n### $*"; }
clean() { env -i HOME=$UHOME USER=${USER:-} PATH=${(j.:.)path} TERM=${TERM:-xterm} TMPDIR=${TMPDIR:-/tmp} LANG=${LANG:-en_US.UTF-8} "$@"; }
cred_guard() {
  local names; names=$(clean env | cut -d= -f1 | grep -E '_API_KEY$|_TOKEN$|_BASE_URL$|_AUTH|^ANTIGRAVITY_' | tr '\n' ' ')
  [[ -z $names ]] || { print -r -- "STOP: credential-like names in the clean environment: $names"; exit 97; }
}
cred_guard
gg() { clean GIT_TERMINAL_PROMPT=0 git "$@"; }
OK=1
ck() { [[ $1 == 0 ]] && print -r -- "CHECK 680 $2: PASS${3:+ ($3)}" || { print -r -- "CHECK 680 $2: FAIL${3:+ ($3)}"; OK=0; }; }
a680() { clean $CONDA -I $SD/a680.py "$@"; }
verdict() {  # $1 step, $2 next command on PASS, $3 next on FAIL
  if (( OK )); then touch $RAW/$1.ok; print -r -- ''; print -r -- "VERDICT 680 $1: PASS"; next "$2"; return 0; fi
  print -r -- ''; print -r -- "VERDICT 680 $1: FAIL (see the FAIL and STOP lines)"; next "$3"; return 1
}
need_v() { [[ $V == <->.<->.<-> ]] || { print -r -- "usage: zsh $THIS $STEP <V> (x.y.z, at least $VMIN: the version the user chose)"; exit 2; }; }
tag_commit() { gg -C $G rev-parse -q --verify "refs/tags/v$V^{commit}" 2>/dev/null; }
target() { gg -C $WT rev-parse HEAD; }
site() { local s=($1/lib/python*/site-packages(N)); print -r -- ${s[1]}; }
prod() { clean $RT/bin/python -I -c 'import importlib.metadata as m; print("graphtraj", m.version("graphtraj"), "| graftling", m.version("graftling"))' 2>&1; }
# this project's Sidecar id, as GraphTraj's host names it (graftling.antigravity.sidecar_id of the resolved project)
sidecar_of() { clean $1 -I -c 'import sys; from pathlib import Path; from graftling.antigravity import sidecar_id; print(sidecar_id("graphtraj", Path(sys.argv[1]).resolve()))' $2; }
guard() {  # every process whose command line names production's venv, and every agy, blocks (never killed)
  local listing hits; listing=$(ps -axww -o pid=,command= 2>&1) || { print -r -- "guard: ps cannot list processes: run this step in a normal Terminal"; return 2; }
  hits=$(print -r -- $listing | grep -E -- "$RT/|(^|/| )agy( |$)" | grep -v -E 'grep -E')
  [[ -z $hits ]] && { print -r -- "guard: no process uses $RT and no agy runs"; return 0; }
  print -r -- "guard: processes using $RT or agy (wait for them to end; never kill them):"; print -r -- $hits | cut -c1-200; return 1
}
# Every step block prints END-OF-STEP as its last line: a block that dies on an error (no FAIL line) never passes.
settle() {
  grep -qE ': FAIL|^STOP' $1 && OK=0
  grep -q '^END-OF-STEP$' $1 || { print -r -- "STOP: the step ended before its last check (see the error above)"; OK=0; }
}
wheels() { WG=($SCR/wheels-$V/graftling-$V-*.whl(N)) WT8=($SCR/wheels-$V/graphtraj-*.whl(N)); (( $#WG == 1 && $#WT8 == 1 )); }
mkdir -p $RAW 2>/dev/null
rm -f $RAW/$STEP.ok 2>/dev/null

case $STEP in
00) need_v
  say "00 Main, read only. Dialog: none."
  { [[ ${${TMPDIR:-/tmp}:A}/ != ${H:A}/* ]]; ck $? "00 TMPDIR ${TMPDIR:-/tmp} outside the Harness"
    clean $CONDA -I -c 'import sys; v, m = (tuple(map(int, a.split("."))) for a in sys.argv[1:3]); sys.exit(v < m)' $V $VMIN; ck $? "00 V $V is at least $VMIN"
    gg -C $G merge-base --is-ancestor $GBASE dev || print -r -- "STOP: graftling dev lacks the approved member hook fix ${GBASE[1,8]}; fast-forward it (the user's decision $DECISION_EVENT): git -C $G merge --ff-only agent/680-member-hook"
    gg -C $G merge-base --is-ancestor $GBASE dev && [[ $(gg -C $G branch --show-current) == dev ]]; ck $? "00 graftling dev checkout $G on dev, at or after ${GBASE[1,8]} (dev $(gg -C $G rev-parse --short dev))"
    [[ -z $(gg -C $G status --porcelain) ]]; ck $? "00 graftling dev checkout clean"
    gg -C $G merge-base --is-ancestor main dev; ck $? "00 graftling main is an ancestor of dev (main can fast-forward)"
    [[ $(gg -C $GM branch --show-current) == main && -z $(gg -C $GM status --porcelain) ]]; ck $? "00 graftling main checkout $GM on main, clean"
    [[ -z $(tag_commit) ]]; ck $? "00 no tag v$V yet"
    print -r -- "  graftling __version__ on dev: $(gg -C $G show dev:src/graftling/__init__.py | grep '^__version__')"
    gg -C $WT merge-base --is-ancestor $TBASE HEAD; ck $? "00 GraphTraj TARGET $(target) (this Worktree's HEAD) contains ${TBASE[1,8]} (683 + 681 + 679)"
    [[ -z $(gg -C $WT status --porcelain -- . ':!scripts/adopt-680/rehearsal' ':!scripts/verify-680/rehearsal' ':!scripts/verify-680/evidence') ]]; ck $? "00 this Worktree clean"
    print -r -- "  src/ changed since ${TBASE[1,8]}: $(gg -C $WT diff --name-only $TBASE HEAD -- src | wc -l | tr -d ' ') files; pyproject.toml changed: $(gg -C $WT diff --quiet $TBASE HEAD -- pyproject.toml && print no || print yes)"
    a680 spec $WT/pyproject.toml $V; ck $? "00 pyproject.toml's graftling requirement admits $V and excludes the published 0.13.1"
    a680 marking-facts $G $V v0.13.1
    [[ ! -e $BK ]]; ck $? "00 no backup $BK yet (I never overwrites one)"
    print -r -- "  production now (information): $(prod)"
    print -r -- "  Antigravity user configuration (information): $GEM/config.json $([[ -f $GEM/config.json ]] && print present || print absent)"
    [[ -f $H/$CONFIG ]]; ck $? "00 production project config $CONFIG present"
    print -r -- END-OF-STEP
  } 2>&1 | tee $RAW/00.txt
  grep -q 'CHANGE NEEDED' $RAW/00.txt && { print -r -- ''; print -r -- "STOP: commit that one-line pyproject.toml change in this Worktree (Stage 2) ONLY after scripts/verify-680's judge PASS, then rerun 00."; }
  settle $RAW/00.txt
  if m=$(decided $V); then
    print -r -- "  marking of $V: $m (the user's decision $DECISION_EVENT; prep writes the section 7 record itself)"
    verdict 00 "zsh $THIS prep $V $m" "report this output to the team"
  else
    print -r -- "  marking of $V: no user decision recorded in this script (DECIDED: $DECIDED)"
    verdict 00 "report to the team: no recorded marking for $V" "report this output to the team"
  fi
  ;;
prep) need_v
  say "prep Main. graftling release commit on dev in $G. Dialog: none. Nothing is tagged, merged or pushed here."
  { [[ -z $(tag_commit) && -z $(gg -C $G status --porcelain) && $(gg -C $G branch --show-current) == dev ]]; ck $? "prep $G clean on dev, no tag v$V"
    [[ -n $MARKING && $MARKING == $(decided $V) ]]; ck $? "prep marking '$MARKING' is the user's decision for $V: $(decided $V || print none) ($DECISION_EVENT)"
    gg -C $G merge-base --is-ancestor $GBASE dev; ck $? "prep dev contains the approved member hook fix ${GBASE[1,8]}"
    (( OK )) && { clean $CONDA -I $SD/a680.py record $G $V $MARKING "$RECORD_TEXT"; ck $? "prep section 7 record of $V and the 0.13.0 (674) label written in both PUBLIC_API.md copies"; }
    (( OK )) && { clean $CONDA -I $SD/a680.py release $G $V ${3:-}; ck $? "prep PUBLIC_API.md section 7 records $V; __version__, the three bundled manifests and the CHANGELOG heading set to $V"; }
    (( OK )) && { gg -C $G commit -qam "graftling $V ($MARKING; 680)" -m "Section 7 records $V as $MARKING, by the user's decision (Worldline user-decision $DECISION_EVENT). Includes the member hook fix cda8049f (680)."; ck $? "prep commit on dev: $(gg -C $G log -1 --format='%h %s')"; }
    gg -C $G show --stat --format='%H %an <%ae> / %cn <%ce>' HEAD | head -6
    print -r -- END-OF-STEP
  } 2>&1 | tee $RAW/prep.txt
  settle $RAW/prep.txt
  if (( OK )); then
    print -r -- ''; print -r -- "AFTER THE USER CONFIRMS releasing graftling $V (and only then), Main runs, in this order:"
    print -r -- "  git -C $GM merge --ff-only dev"
    print -r -- "  git -C $GM tag -a v$V -m 'graftling $V (680)'"
    print -r -- "  git -C $GM push origin dev main v$V"
  fi
  verdict prep "zsh $THIS W $V    (after the three commands above)" "report this output to the team"
  ;;
W) need_v
  say "W Main. Wheels from git archive into $SCR/wheels-$V. Dialog: none. Network: none."
  { tc=$(tag_commit); [[ -n $tc && $tc == $(gg -C $G rev-parse main) && $tc == $(gg -C $G rev-parse dev) ]]; ck $? "W tag v$V = main = dev = ${tc:-none}"
    T=$(target); rm -rf $SCR/wheels-$V $SCR/wsrc; mkdir -p $SCR/wheels-$V $SCR/wsrc/graftling $SCR/wsrc/graphtraj
    gg -C $G archive v$V | tar -x -C $SCR/wsrc/graftling && gg -C $WT archive $T | tar -x -C $SCR/wsrc/graphtraj; ck $? "W git archive v$V and TARGET $T"
    for d in $SCR/wsrc/graftling $SCR/wsrc/graphtraj; do
      (cd $SCR && clean $CONDA -m pip wheel --no-deps --no-build-isolation --disable-pip-version-check --no-cache-dir -q -w $SCR/wheels-$V $d) 2>&1 | grep -v 'Caches/pip' | tail -3
    done
    wheels; ck $? "W one graftling $V wheel and one graphtraj wheel: ${WG:t} ${WT8:t}"
    [[ $(a680 version-of $WG[1]) == $V ]]; ck $? "W graftling wheel version $V"
    a680 wheel-manifests $WG[1] $V; ck $? "W graftling wheel's __version__ and bundled manifests (dsh, pi, claude-plugin) all $V"
    a680 requires $WT8[1] $V; ck $? "W graphtraj wheel's Requires-Dist admits $V and excludes the published 0.13.1"
    (cd $SCR/wheels-$V && shasum -a 256 *.whl > SHA256SUMS && cat SHA256SUMS) && print -r -- "graftling v$V $tc | graphtraj $T" > $SCR/wheels-$V/COMMITS
    print -r -- END-OF-STEP
  } 2>&1 | tee $RAW/W.txt
  settle $RAW/W.txt
  verdict W "zsh $THIS T $V    (Main starts it as a Runtime background command; it ends with its own verdict)" "report this output to the team"
  ;;
T) need_v
  say "T Main, Runtime background command; waits for every shard. Full suite of TARGET with the v$V wheel, pytest temp under TMPDIR=${TMPDIR:-/tmp} (outside the Harness). Dialog: none. Network: none."
  { wheels || { print -r -- "STOP: run W first"; exit 1; }
    T=$(target) O=$SCR/suite-${T[1,12]}
    [[ ${${TMPDIR:-/tmp}:A}/ != ${H:A}/* ]]; ck $? "T pytest temp under TMPDIR ${TMPDIR:-/tmp}, outside the Harness"
    if [[ -f $O/suite.txt ]] && grep -q '^exit=' $O/suite.txt && grep -q "^candidate: $T " $O/run.txt && grep -q "graftling wheel sha256 $(shasum -a 256 $WG[1] | cut -d' ' -f1)" $O/run.txt; then
      print -r -- "REUSED: the finished record $O (candidate exactly TARGET, the same graftling wheel)"
    else
      [[ -e $O ]] && mv $O $O.before-$(date +%Y%m%dT%H%M%S)
      TV=$SCR/tvenv TS=$WT RUNTMP=${${TMPDIR:-/tmp}:A}/adopt-680-T-$(date +%Y%m%dT%H%M%S)
      [[ $(target) == $T && -z $(gg -C $WT status --porcelain -- src tests pyproject.toml) ]] || { print -r -- "STOP: this Worktree is not clean at TARGET"; exit 1; }
      rm -rf $TV; mkdir -p $O $RUNTMP
      clean $CONDA -m venv --system-site-packages $TV && sp=$(site $RT) D=$(site $TV) \
        && cp -Rp $sp/click $sp/click-*.dist-info(N) $sp/yaml $sp/_yaml(N) $sp/[Pp]y[Yy][Aa][Mm][Ll]-*.dist-info(N) $sp/websockets $sp/websockets-*.dist-info(N) $D/ \
        && clean $TV/bin/python -m pip install -q --disable-pip-version-check --no-cache-dir --no-index --no-deps $WG[1] \
        && clean $TV/bin/python -m pip install -q --disable-pip-version-check --no-cache-dir --no-index --no-deps --no-build-isolation -e $TS 2>&1 | grep -vi cache
      { print -r -- "candidate: $T (this Worktree, clean at TARGET; editable install)"; print -r -- "graftling wheel sha256 $(shasum -a 256 $WG[1] | cut -d' ' -f1) (v$V)"
        print -r -- "pytest temp root: $RUNTMP (outside the Harness)"; print -r -- "launch environment: HOME USER PATH TERM TMPDIR LANG only"
        (cd ${TMPDIR:-/tmp} && clean $TV/bin/python -I -c 'import graftling, graphtraj, pytest; print("test interpreter: graftling", graftling.__version__, "| graphtraj", graphtraj.__file__, "| pytest", pytest.__version__)'); } > $O/run.txt
      cat $O/run.txt
      extra=(${(Q)${(z)${ADOPT680_PYTEST_ARGS:-}}}); (( $#extra )) && print -r -- "REHEARSAL: extra pytest args: $extra" | tee -a $O/run.txt
      print -r -- "$(date +%T) started (${ADOPT680_SHARDS:-6} shards; this process waits for them)"
      (cd $TS && clean env TMPDIR=$RUNTMP $TV/bin/python scripts/run_test_shards.py --shards ${ADOPT680_SHARDS:-6} --timeout 1500 --log-dir $O/shards -- -rA $extra > $O/suite.txt 2>&1 < /dev/null)
      print -r -- "exit=$?" >> $O/suite.txt; print -r -- "$(date +%T) ended: $(tail -3 $O/suite.txt | tr '\n' ' ')"
    fi
    def=$(sed -n 's/^current_definition: *//p' $D516/task.yml | head -1)
    print -r -- "Task 516's current definition (its task.yml current_definition): $def"
    clean $CONDA -I - $O/suite.txt $D516/$def <<'EOF'
import re, sys
suite, known_file = open(sys.argv[1]).read(), open(sys.argv[2]).read()
# Task 516 lists ids with or without the leading tests/, often in Markdown bold followed directly by a full-width
# parenthesis (**...py::name[param]**（502...): an id ends at whitespace, `, *, comma, ;, ), （, ） or ：.
# Both sides are compared without tests/.
bare = lambda item: item[len('tests/'):] if item.startswith('tests/') else item
failed = sorted({bare(m) for line in suite.splitlines() if line.startswith(('FAILED', 'ERROR'))
                 for m in re.findall(r'(tests/[\w/.-]+\.py::[^\s]+)', line)})
known = {bare(m) for m in re.findall(r'((?:tests/)?[\w/.-]+\.py::[^\s`*,;)（）：]+)', known_file)}
new = [item for item in failed if item not in known]
abnormal = [line for line in suite.splitlines() if 'ABNORMAL' in line]
exit_line = [line for line in suite.splitlines() if line.startswith('exit=')]
passed = [line for line in suite.splitlines() if re.search(r"\d+ passed", line)]
print(f'totals: {passed[-1:]}; {exit_line}')
for item in failed:
    print(f'  {"known (516)" if item in known else "NEW"}: {item}')
for line in abnormal:
    print(f'  ABNORMAL: {line}')
print(f'516 known file: {sys.argv[2].rsplit("/", 1)[-1]}; failed ids {len(failed)}, NEW {len(new)}, ABNORMAL {len(abnormal)}')
sys.exit(1 if new or abnormal or not exit_line or not passed else 0)
EOF
    ck $? "T tests passed, no NEW failure (Task 516's current definition) and no ABNORMAL shard"
    print -r -- END-OF-STEP
  } 2>&1 | tee $RAW/T.txt
  settle $RAW/T.txt
  verdict T "zsh $THIS P $V" "report this output to the team"
  ;;
P) need_v; need_checker
  say "P Main, scratch only (production and ~/.gemini/config are only read). Dialog: none."
  { wheels || { print -r -- "STOP: run W first"; exit 1; }
    PV=$SCR/pvenv PP=$SCR/pproject PGEM=$SCR/pgemini; rm -rf $PV $PP $PGEM $PRED; mkdir -p $PP $PGEM $PRED/harness $PRED/gemini
    clean $CONDA -m venv $PV && clean $PV/bin/python -m pip install -q --disable-pip-version-check --no-cache-dir --no-index --no-deps $WG[1] $WT8[1] \
      && sp=$(site $RT) D=$(site $PV) && cp -Rp $sp/click $sp/click-*.dist-info(N) $sp/yaml $sp/_yaml(N) $sp/[Pp]y[Yy][Aa][Mm][Ll]-*.dist-info(N) $sp/websockets $sp/websockets-*.dist-info(N) $D/
    ck $? "P scratch venv with both wheels"
    HID=$(sidecar_of $PV/bin/python $H) PID=$(sidecar_of $PV/bin/python $PP)
    [[ $HID == graphtraj-[0-9a-f](#c16) && $PID == graphtraj-[0-9a-f](#c16) && $HID != $PID ]]; ck $? "P this project's Sidecar id: $HID (scratch project's: $PID)"
    (( OK )) || { print -r -- "STOP: no Sidecar id"; exit 1; }
    for f in $AGFILES $CONFIG; do [[ -f $H/$f ]] && { mkdir -p $PP/${f:h}; cp -p $H/$f $PP/$f; }; done
    a680 map $H $PP $PP/**/*(.D)
    if [[ -e $GEM/config.json ]]; then cp -p $GEM/config.json $PGEM/config.json && a680 map $HID $PID $PGEM/config.json; ck $? "P copy of $GEM/config.json (read only; this project's Sidecar id mapped to the scratch one, so an existing entry is not duplicated)"; else print -r -- "  $GEM/config.json absent: the prediction is a new one"; fi
    [[ -d $GEM/sidecars/$HID ]] && { mkdir -p $PGEM/sidecars && cp -Rp $GEM/sidecars/$HID $PGEM/sidecars/$PID; a680 map $RT $PV $PGEM/sidecars/$PID/*(.D); a680 map $H $PP $PGEM/sidecars/$PID/*(.D); }
    (cd $PP && clean $PV/bin/python -m graphtraj.runtimes.antigravity.host configuration --project $PP --write --gemini-config-dir $PGEM) > $RAW/P-configuration.txt 2>&1; ck $? "P the new product's Antigravity configuration --write (with its Sidecar) in the scratch project and gemini dir"
    clean $PV/bin/python -I $SD/a680.py checker $PP/$HCONF $CHECK_MODEL $CHECK_LEVEL; ck $? "P local checker override on the scratch host config"
    clean $PV/bin/python -I $SD/a680.py exempt $PP/$CONFIG; ck $? "P exempt_tasks append on the scratch config"
    v=$(cd $PP && clean $PV/bin/graphtraj doctor 2>&1); print -r -- "$v" | head -20 | sed 's/^/  doctor: /'
    for f in $AGFILES $CONFIG; do [[ -f $PP/$f ]] && { mkdir -p $PRED/harness/${f:h}; cp -p $PP/$f $PRED/harness/$f; }; done
    cp -p $PGEM/config.json $PRED/gemini/config.json && mkdir -p $PRED/gemini/sidecars/$HID && cp -p $PGEM/sidecars/$PID/sidecar.json $PRED/gemini/sidecars/$HID/sidecar.json
    ck $? "P predicted ~/.gemini/config files: config.json and sidecars/$HID/sidecar.json"
    a680 map $PV $RT $PRED/**/*(.D)      # the scratch venv stands for .venv-runtime
    a680 map $PP $H $PRED/**/*(.D)
    a680 map $PID $HID $PRED/gemini/config.json
    for f in $AGFILES $CONFIG; do
      if [[ ! -f $H/$f ]]; then print -r -- "NEW       $f"; elif cmp -s $H/$f $PRED/harness/$f; then print -r -- "UNCHANGED $f"; else print -r -- "CHANGED   $f"; diff $H/$f $PRED/harness/$f | head -12 | sed -E -e 's/^/    /' -e 's/("(model|reasoning_effort)": )"[^"]*"/\1"<run-time value>"/'; fi
    done
    for f in config.json sidecars/$HID/sidecar.json; do
      if [[ ! -f $GEM/$f ]]; then print -r -- "NEW       ~/.gemini/config/$f"; elif cmp -s $GEM/$f $PRED/gemini/$f; then print -r -- "UNCHANGED ~/.gemini/config/$f"; else print -r -- "CHANGED   ~/.gemini/config/$f"; diff $GEM/$f $PRED/gemini/$f | head -12 | sed 's/^/    /'; fi
    done
    print -r -- "  predicted sidecar.json: $(tr -d '\n' < $PRED/gemini/sidecars/$HID/sidecar.json | cut -c1-400)"
    [[ $(ls $PRED/harness/**/*(.D) | wc -l | tr -d ' ') == $(( $#AGFILES + 1 )) && $(ls $PRED/gemini/**/*(.D) | wc -l | tr -d ' ') == 2 ]]; ck $? "P prediction holds the $#AGFILES Antigravity files, the config, config.json and sidecar.json"
    ! grep -rqF -- "$PP" $PRED && ! grep -rqF -- "$PV" $PRED && ! grep -rqF -- "$PID" $PRED; ck $? "P no scratch path or id left in the prediction"
    print -r -- END-OF-STEP
  } 2>&1 | tee $RAW/P.txt
  settle $RAW/P.txt
  verdict P "Main ends its session (/exit); then THE USER, in a normal Terminal, with no agy running: zsh $THIS I $V" "report this output to the team"
  ;;
I) need_v; need_checker
  print -r -- "[I] THE USER, in a normal Terminal, after Main exited and with no agy running. Dialog: none (one Enter). Backup, then ONE pip install of both v$V wheels into $RT, the Antigravity configuration --write with the managed Sidecar into $GEM, exempt_tasks [\"516\"], doctor. Enter to continue, Ctrl-C to stop."
  read -r answer
  rm -f $RAW/I.started
  { [[ ! -e $BK ]] || { print -r -- "STOP: $BK exists; I never overwrites a backup. Tell Main."; exit 1; }
    [[ -f $RAW/W.ok && -f $RAW/T.ok && -f $RAW/P.ok && -d $PRED ]] && wheels || { print -r -- "STOP: W, T or P has not passed. Nothing changed."; exit 1; }
    (cd $SCR/wheels-$V && shasum -a 256 -c SHA256SUMS) || { print -r -- "STOP: wheels changed since W. Nothing changed."; exit 1; }
    guard || { print -r -- "STOP: production or agy is in use (above). Nothing changed; rerun I when it has ended."; exit 1; }
    HID=$(ls $PRED/gemini/sidecars)
    say "backup to $BK (kept until the user releases it)"
    mkdir -p $BK/tools $BK/files $BK/gemini && chmod 700 $BK && cp -p $THIS $SD/a680.py $BK/tools/ && print -r -- $H > $BK/tools/HARNESS && print -r -- $WT > $BK/tools/WORKTREE && print -r -- $HID > $BK/tools/SIDECAR || exit 1
    cp -Rp $RT $BK/venv && diff -rq $RT $BK/venv > /dev/null; ck $? "I venv copied to $BK/venv"
    : > $BK/absent.txt; for f in $AGFILES $CONFIG; do if [[ -f $H/$f ]]; then mkdir -p $BK/files/${f:h} && cp -p $H/$f $BK/files/$f; else print -r -- "harness $f" >> $BK/absent.txt; fi; done
    if [[ -f $GEM/config.json ]]; then cp -p $GEM/config.json $BK/gemini/config.json; else print -r -- "gemini config.json" >> $BK/absent.txt; fi
    if [[ -d $GEM/sidecars/$HID ]]; then mkdir -p $BK/gemini/sidecars && cp -Rp $GEM/sidecars/$HID $BK/gemini/sidecars/$HID; else print -r -- "gemini sidecars/$HID" >> $BK/absent.txt; fi
    print -r -- "absent before (R removes them): $(tr '\n' ';' < $BK/absent.txt)"
    print -r -- "before: $(prod)" > $BK/versions.txt; touch $BK/COMPLETE; print -r -- "backup COMPLETE: $BK"
    touch $BK/INSTALL-STARTED $RAW/I.started
    clean $RT/bin/python -m pip install --disable-pip-version-check --no-cache-dir --force-reinstall --no-deps --no-index $WG[1] $WT8[1]; ck $? "I one pip install of ${WG:t} and ${WT8:t}"
    (cd $H && clean $RT/bin/python -m graphtraj.runtimes.antigravity.host configuration --project $H --write) > $RAW/I-configuration.txt 2>&1; ck $? "I Antigravity configuration --project <Harness> --write (managed Sidecar into $GEM)"
    clean $RT/bin/python -I $SD/a680.py checker $H/$HCONF $CHECK_MODEL $CHECK_LEVEL; ck $? "I local lightweight checker override in $HCONF (values from the run-time variables)"
    clean $RT/bin/python -I $SD/a680.py exempt $H/$CONFIG; ck $? "I task_graph.exempt_tasks [\"516\"] in $CONFIG (after the new graphtraj is installed)"
    v=$(cd $H && clean $RT/bin/graphtraj doctor 2>&1); r=$?; print -r -- "$v" | head -30 | sed 's/^/  doctor: /'; ck $r "I graphtraj doctor exit 0"
    pv=$(prod); [[ $pv == "graphtraj "*" | graftling $V" ]]; ck $? "I production: $pv"
    sp=$(site $RT); for w in $WG[1] $WT8[1]; do n=${${w:t}%%-*}; grep -qF "${w:t}" $sp/$n-*.dist-info/direct_url.json; ck $? "I $n installed from ${w:t}"; done
    pc=$(clean $RT/bin/python -m pip check --disable-pip-version-check 2>&1); ck $? "I pip check" "${pc[1,100]}"
    a680 compare $PRED/harness $H; ck $? "I every written Harness file equals P's prediction"
    a680 compare $PRED/gemini $GEM; ck $? "I config.json and the Sidecar equal P's prediction"
    print -r -- END-OF-STEP
  } 2>&1 | tee $RAW/I.txt
  settle $RAW/I.txt
  if (( ! OK )) && [[ -e $RAW/I.started ]]; then verdict I "" "zsh $BK/tools/steps.zsh R    (rollback; then tell Main)"; exit 1; fi
  verdict I "cd $H && claude --continue    (then Main runs: zsh $THIS done $V)" "tell Main (production unchanged: the install had not started)"
  ;;
done) need_v; need_checker
  say "done Main, read only. Dialog: none."
  { wheels; pv=$(prod); [[ $pv == "graphtraj "*" | graftling $V" ]]; ck $? "done production: $pv"
    sp=$(site $RT); for w in $WG[1] $WT8[1]; do n=${${w:t}%%-*}; grep -qF "${w:t}" $sp/$n-*.dist-info/direct_url.json; ck $? "done $n from ${w:t}"; done
    clean $RT/bin/python -I -c 'import graftling.antigravity as a; a.NoticePush, a.AgentapiHandshake, a.run_sidecar; print("NoticePush, AgentapiHandshake, run_sidecar importable")'; ck $? "done graftling NoticePush and the handshake importable in production"
    clean $RT/bin/python -I -c 'from graftling.antigravity.driver import AntigravityDriver, antigravity_child_driver; from graftling.antigravity.acp import AntigravityExecution; from graphtraj.runtimes.antigravity.child import prepare_role; from graphtraj.runtimes.antigravity.managed_session import __name__ as m; import graphtraj.runtimes.antigravity.stop_hook; print("antigravity child driver, execution, role mapping, managed session and Stop hook importable")'; ck $? "done antigravity child Runtime available in production (679/678/682) and the Stop hook (681)"
    grep -q 'graphtraj.runtimes.antigravity.stop_hook' $H/$PLUG/hooks.json; ck $? "done production hooks.json names the Stop completion-check hook"
    clean $RT/bin/python -I $SD/a680.py checker-is $H/$HCONF $CHECK_MODEL $CHECK_LEVEL; ck $? "done the local checker override holds the run-time model and level"
    out=$(cd $H && print -r -- '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"tasks","arguments":{"action":"execute","feature":"worldline_read","arguments":{}}}}' | clean $RT/bin/graphtraj-mcp 2>/dev/null | tail -1)
    a680 worldline "$out"; ck $? "done 683: a default worldline_read through graphtraj-mcp answers a bounded slice (<= 20 events, <= 256 KiB, total/start/stop)"
    clean $RT/bin/python -I $SD/a680.py exempt $H/$CONFIG | grep -q 'already present'; ck $? "done $CONFIG names task_graph.exempt_tasks [\"516\"]"
    (cd $H && clean $RT/bin/graphtraj doctor > $RAW/done-doctor.txt 2>&1); ck $? "done graphtraj doctor exit 0"
    (cd $H && clean $RT/bin/graphtraj task graph --view current > /dev/null 2>&1); ck $? "done public CLI graphtraj task graph --view current exit 0"
    out=$(cd $H && print -r -- '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}' | clean $RT/bin/graphtraj-mcp 2>/dev/null | tail -1)
    [[ $out == *'"subagents"'* && $out == *'"tasks"'* ]]; ck $? "done graphtraj-mcp initialize + tools/list names subagents and tasks"
    HID=$(ls $PRED/gemini/sidecars); cmd=$(clean $RT/bin/python -I -c 'import json, sys; print(json.load(open(sys.argv[1]))["command"])' $GEM/sidecars/$HID/sidecar.json 2>&1)
    [[ -x $cmd && $cmd == $RT/* ]]; ck $? "done the Sidecar $HID runs $cmd (production's Python, executable)"
    a680 compare $PRED/harness $H && a680 compare $PRED/gemini $GEM; ck $? "done the written files still equal P's prediction"
    [[ -e $BK/COMPLETE ]]; ck $? "done backup kept: $BK"
    print -r -- END-OF-STEP
  } 2>&1 | tee $RAW/done.txt
  settle $RAW/done.txt
  verdict done "none: Task 680 adoption complete (backup $BK stays until the user releases it; rollback: zsh $BK/tools/steps.zsh R). The Sidecar starts with the next agy launch." "report this output to the team"
  ;;
R)
  print -r -- "[R] THE USER, after Main exited and with no agy running. Dialog: none (one Enter). Restores $RT, the plugin, host and config files, $GEM/config.json and this project's Sidecar from $BK; the current ones go to $BK/after-install-<time>. Enter to continue, Ctrl-C to stop."
  read -r answer
  { [[ -e $BK/COMPLETE ]] || { print -r -- "STOP: no complete backup in $BK"; exit 1; }
    guard || { print -r -- "STOP: production or agy is in use (above). Nothing restored."; exit 1; }
    HID=$(<$BK/tools/SIDECAR)
    KEEP=$BK/after-install-$(date +%Y%m%dT%H%M%S); mkdir -p $KEEP/files $KEEP/gemini/sidecars
    mv $RT $KEEP/venv && cp -Rp $BK/venv $RT && diff -rq $BK/venv $RT > /dev/null; ck $? "R venv restored"
    for f in $AGFILES $CONFIG; do
      [[ -f $H/$f ]] && { mkdir -p $KEEP/files/${f:h}; cp -p $H/$f $KEEP/files/$f; }
      if [[ -f $BK/files/$f ]]; then cp -p $BK/files/$f $H/$f; else rm -f $H/$f; fi
    done
    for f in $AGFILES $CONFIG; do if [[ -f $BK/files/$f ]]; then cmp -s $BK/files/$f $H/$f; ck $? "R $f restored"; else [[ ! -e $H/$f ]]; ck $? "R $f removed (absent before)"; fi; done
    [[ -f $GEM/config.json ]] && cp -p $GEM/config.json $KEEP/gemini/config.json
    if [[ -f $BK/gemini/config.json ]]; then cp -p $BK/gemini/config.json $GEM/config.json; cmp -s $BK/gemini/config.json $GEM/config.json; ck $? "R $GEM/config.json restored"
    else rm -f $GEM/config.json; [[ ! -e $GEM/config.json ]]; ck $? "R $GEM/config.json removed (absent before)"; fi
    [[ -d $GEM/sidecars/$HID ]] && mv $GEM/sidecars/$HID $KEEP/gemini/sidecars/$HID
    if [[ -d $BK/gemini/sidecars/$HID ]]; then cp -Rp $BK/gemini/sidecars/$HID $GEM/sidecars/$HID; diff -rq $BK/gemini/sidecars/$HID $GEM/sidecars/$HID > /dev/null; ck $? "R $GEM/sidecars/$HID restored"
    else [[ ! -e $GEM/sidecars/$HID ]]; ck $? "R $GEM/sidecars/$HID removed (absent before)"; fi
    print -r -- "now: $(prod) | $(cat $BK/versions.txt)"
    print -r -- END-OF-STEP
  } 2>&1 | tee $BK/R.txt
  settle $BK/R.txt
  verdict R "cd $H && claude --continue    (and tell Main the rollback ran)" "tell Main (hand $BK/R.txt to the team)"
  ;;
*) print -r -- "usage: zsh $THIS 00|prep|W|T|P|I|done <V> ... | R"; exit 2 ;;
esac
