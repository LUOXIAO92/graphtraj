#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 676 stage 2 steps: release graftling V (0.13.0 published; the user chose 0.13.1, user-decision 20261201T104804.639054+0900) and
# adopt it with GraphTraj dev (668 + 673 + 674 bundle + 675, plus Stage 2's pyproject requirement change) into this
# Harness's production: <Harness>/.venv-runtime, <Harness>/.agents/plugins/graphtraj/ (refreshed by the product's own
# configuration --write, now with register_agentapi.py), the managed Sidecar of this project in the user's
# ~/.gemini/config (sidecars/<id>/sidecar.json + config.json sidecars.<id>.enabled) and task_graph.exempt_tasks
# ["516"] in <Harness>/.graphtraj/core/config.yml. Nothing here starts agy, agentapi, the Sidecar or Antigravity, and
# no step tags, pushes or merges by itself: prep prints those commands for Main to run after the user confirms.
# Run one step at a time:  zsh <this file> <STEP> <V> ...     ONE ordered list:
#   00 V -> prep V <compatible|incompatible> -> [user confirms; Main runs the printed merge/tag/push] -> W V
#   -> T V (Main starts it as a Runtime background command) -> P V -> [Main exits] USER: I V -> USER resumes Main
#   -> done V.   Rollback: R (the USER, after Main exits), from the backup's own copy: zsh <Harness>/tmp/676/backup/tools/steps.zsh R
# Each step prints who runs it and its one dialog (none in every step), its CHECK lines, its verdict and, LAST, the
# ready-to-paste next command with real values.
#   00 V    Main, read only. zsh; TMPDIR outside the Harness; V is x.y.z >= 0.13.0 (now 0.13.1); graftling dev checkout at or after
#           d5445ad7 (677), clean, main an ancestor of dev, no tag vV; GraphTraj TARGET = this Worktree's HEAD, a
#           descendant of 3adf26cb (677 bundle), clean; pyproject's graftling requirement admits V and excludes the published 0.12.0 (STOP
#           otherwise, printing the one-line change for Stage 2 to commit); production's versions (information);
#           <Harness>/tmp/676/backup absent. Writes only <Harness>/tmp/676/raw/00.txt. <10 s.
#   prep V M  Main. In the graftling dev checkout: __version__ = V and CHANGELOG "## Unreleased" -> "## V (M)", one
#           commit on dev. Prints, for Main to run only after the user confirms the release: fast-forward main to dev
#           in <Harness>/graftling, the annotated tag vV, the push of dev, main and vV.
#   W V     Main. Wheels into <Harness>/tmp/676/wheels-V: graftling from `git archive vV` (tag = main = dev; wheel
#           version V) and graphtraj from `git archive TARGET` (its Requires-Dist admits V, excludes 0.12.0); SHA256SUMS.
#   T V     Main, as a Runtime background command; this process waits for every shard. Reuses a finished record in
#           <Harness>/tmp/676/suite-<target> for exactly TARGET and the vV wheel; otherwise the full suite through
#           scripts/run_test_shards.py (6 shards) in this Worktree (clean, HEAD = TARGET, editable install into a scratch
#           venv) with the vV wheel, pytest temp under TMPDIR=${TMPDIR:-/tmp} (outside the Harness; checked).
#           FAILED/ERROR ids are classified against Task 516's CURRENT definition only (its task.yml
#           current_definition). ~25-30 min.
#   P V     Main, scratch only. A scratch venv with both wheels; a scratch project holding copies of production's
#           Antigravity plugin and host files and project config (paths mapped); a scratch --gemini-config-dir holding a
#           copy of the user's ~/.gemini/config/config.json (when present; read only) and of this project's Sidecar
#           directory (when present). The NEW product's `configuration --project <scratch> --write --gemini-config-dir
#           <scratch>` and the exempt_tasks append run there; mapped back (scratch venv -> .venv-runtime, scratch
#           project -> Harness, scratch Sidecar id -> this project's id), that is the prediction
#           <Harness>/tmp/676/predict/{harness,gemini}/ that I must reproduce. Lists UNCHANGED/CHANGED/NEW.
#   I V     THE USER, in a normal Terminal, after Main exited. Strict guard: STOPs while any process uses
#           .venv-runtime or any agy runs (agy writes ~/.gemini/config). Backup to <Harness>/tmp/676/backup: the venv,
#           the plugin and host files, the project config, ~/.gemini/config/config.json and this project's Sidecar
#           directory (each when present; the absent ones listed), R's tools; kept until the user releases it. ONE pip
#           --force-reinstall --no-deps --no-index of both wheels; Antigravity `configuration --project <Harness>
#           --write` WITH the managed Sidecar into ~/.gemini/config; THEN exempt_tasks ["516"]; graphtraj doctor;
#           versions and wheel files; pip check; every written file equals P's prediction. One Enter to start.
#   done V  Main (resumed), read only: production versions and sources, NoticePush and the handshake importable, the
#           config key, doctor, the public CLI and MCP entry, the Sidecar files (its command exists), files still equal
#           the prediction, the backup kept.
#   R       THE USER, after Main exited: restores the venv, plugin/host/config files, config.json and the Sidecar
#           directory from the backup (removing what was absent before); the replaced ones go to after-install-<time>.
# Never touched: <Harness>/tmp/662/backup and any other backup; nothing is pruned.
# Credentials: every started process gets an ALLOWLIST environment (clean(): HOME USER PATH TERM TMPDIR LANG);
# cred_guard STOPs on a credential-like name (names only).
# Rehearsal only (Engineer; Main leaves them unset): ADOPT676_H, ADOPT676_WT, ADOPT676_G, ADOPT676_GM, ADOPT676_STUB,
# ADOPT676_HOME (a scratch HOME: its .gemini/config stands for the user's), ADOPT676_PYTEST_ARGS, ADOPT676_SHARDS.
emulate -L zsh
setopt pipe_fail no_unset no_bg_nice extended_glob
THIS=${0:A}
SD=${0:A:h}
if [[ -f $SD/HARNESS ]]; then H0=$(<$SD/HARNESS) WT0=$(<$SD/WORKTREE)   # R from the backup's own copy
else WT0=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel 2>/dev/null); H0=${WT0:h:h:h:h}; fi
H=${ADOPT676_H:-$H0}
WT=${ADOPT676_WT:-$WT0}
G=${ADOPT676_G:-$H0/.graphtraj/core/worktrees/graftling-dev}   # graftling dev checkout (integration)
GM=${ADOPT676_GM:-$H0/graftling}                               # graftling main checkout (same repository)
UHOME=${ADOPT676_HOME:-$HOME}
GEM=$UHOME/.gemini/config                                      # Antigravity's user configuration (the product's default)
STEP=${1:-}
V=${2:-}
VMIN=0.13.0                                                    # V is a parameter: 0.13.0 or a later x.y.z (e.g. 0.13.1)
path=($HOME/.local/bin /opt/homebrew/bin /usr/local/bin $path)
[[ -n ${ADOPT676_STUB:-} ]] && path=($ADOPT676_STUB $path)
CONDA=$HOME/miniconda3/bin/python3.13
GBASE=d5445ad791713f6997a04bad1ae3c1f8d5b0005a      # graftling dev with 674 r3 + 677 (agy agentapi send-message)
TBASE=3adf26cbd4ad28341cd07b286f62df1f51cbc808      # GraphTraj dev with 668 + 673 + 674 bundle + 675 + 677 bundle
# The user's recorded markings, <version>:<marking> (prep refuses a version or marking not listed here; add a new
# entry only when Main names the user's recorded decision for it):
RECORDED=(0.13.0:incompatible 0.13.1:compatible)    # 0.13.0: user-decision 20261201T005746.440353+0900;
                                                    # 0.13.1: user-decision 20261201T104804.639054+0900
[[ -n ${ADOPT676_RECORDED:-} ]] && RECORDED+=(${=ADOPT676_RECORDED})   # rehearsal only (scratch versions)
recorded() { local e; for e in $RECORDED; do [[ ${e%%:*} == $1 ]] && { print -r -- ${e#*:}; return 0; }; done; return 1; }
MARKING=$(recorded ${2:-} || print -r -- NONE)
RT=$H/.venv-runtime
SCR=$H/tmp/676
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
ck() { [[ $1 == 0 ]] && print -r -- "CHECK 676 $2: PASS${3:+ ($3)}" || { print -r -- "CHECK 676 $2: FAIL${3:+ ($3)}"; OK=0; }; }
a676() { clean $CONDA -I $SD/a676.py "$@"; }
verdict() {  # $1 step, $2 next command on PASS, $3 next on FAIL
  if (( OK )); then touch $RAW/$1.ok; print -r -- ''; print -r -- "VERDICT 676 $1: PASS"; next "$2"; return 0; fi
  print -r -- ''; print -r -- "VERDICT 676 $1: FAIL (see the FAIL and STOP lines)"; next "$3"; return 1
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
    gg -C $G merge-base --is-ancestor $GBASE dev && [[ $(gg -C $G branch --show-current) == dev ]]; ck $? "00 graftling dev checkout $G on dev, at or after ${GBASE[1,8]} (dev $(gg -C $G rev-parse --short dev))"
    [[ -z $(gg -C $G status --porcelain) ]]; ck $? "00 graftling dev checkout clean"
    gg -C $G merge-base --is-ancestor main dev; ck $? "00 graftling main is an ancestor of dev (main can fast-forward)"
    [[ $(gg -C $GM branch --show-current) == main && -z $(gg -C $GM status --porcelain) ]]; ck $? "00 graftling main checkout $GM on main, clean"
    [[ -z $(tag_commit) ]]; ck $? "00 no tag v$V yet"
    print -r -- "  graftling __version__ on dev: $(gg -C $G show dev:src/graftling/__init__.py | grep '^__version__')"
    gg -C $WT merge-base --is-ancestor $TBASE HEAD; ck $? "00 GraphTraj TARGET $(target) (this Worktree's HEAD) contains ${TBASE[1,8]} (668 + 673 + 675 + 677)"
    [[ -z $(gg -C $WT status --porcelain -- . ':!scripts/adopt-676/rehearsal' ':!scripts/verify-676/rehearsal') ]]; ck $? "00 this Worktree clean"
    print -r -- "  src/ changed since ${TBASE[1,8]}: $(gg -C $WT diff --name-only $TBASE HEAD -- src | wc -l | tr -d ' ') files; pyproject.toml changed: $(gg -C $WT diff --quiet $TBASE HEAD -- pyproject.toml && print no || print yes)"
    a676 spec $WT/pyproject.toml $V; ck $? "00 pyproject.toml's graftling requirement admits $V and excludes 0.12.0"
    [[ ! -e $BK ]]; ck $? "00 no backup $BK yet (I never overwrites one)"
    print -r -- "  production now (information): $(prod)"
    print -r -- "  Antigravity user configuration (information): $GEM/config.json $([[ -f $GEM/config.json ]] && print present || print absent)"
    [[ -f $H/$CONFIG ]]; ck $? "00 production project config $CONFIG present"
    print -r -- END-OF-STEP
  } 2>&1 | tee $RAW/00.txt
  grep -q 'CHANGE NEEDED' $RAW/00.txt && { print -r -- ''; print -r -- "STOP: commit that one-line pyproject.toml change in this Worktree (Stage 2), then rerun 00."; }
  settle $RAW/00.txt
  if [[ $MARKING == NONE ]]; then
    print -r -- "  marking of $V: NONE recorded (RECORDED: $RECORDED). Before prep, Main records the user's marking for $V in RECORDED."
    verdict 00 "zsh $THIS prep $V <the user's recorded marking>    (prep refuses a marking not in RECORDED)" "report this output to the team"
  else
    print -r -- "  marking of $V: $MARKING (the user's recorded decision; RECORDED: $RECORDED)"
    verdict 00 "zsh $THIS prep $V $MARKING    (the user's recorded marking)" "report this output to the team"
  fi
  ;;
prep) need_v
  say "prep Main. graftling release commit on dev in $G. Dialog: none. Nothing is tagged, merged or pushed here."
  { [[ -z $(tag_commit) && -z $(gg -C $G status --porcelain) && $(gg -C $G branch --show-current) == dev ]]; ck $? "prep $G clean on dev, no tag v$V"
    [[ -n ${3:-} && ${3:-} == $MARKING ]]; ck $? "prep marking '${3:-}' is the user's recorded marking of $V: $MARKING (RECORDED: $RECORDED)"
    (( OK )) && { clean $CONDA -I $SD/a676.py release $G $V ${3:-}; ck $? "prep PUBLIC_API.md section 7 records $V; __version__, the three bundled manifests and the CHANGELOG heading set to $V"; }
    (( OK )) && { gg -C $G commit -qam "graftling $V (676)"; ck $? "prep commit on dev: $(gg -C $G log -1 --format='%h %s')"; }
    gg -C $G show --stat --format='%H %an <%ae> / %cn <%ce>' HEAD | head -6
    print -r -- END-OF-STEP
  } 2>&1 | tee $RAW/prep.txt
  settle $RAW/prep.txt
  if (( OK )); then
    print -r -- ''; print -r -- "AFTER THE USER CONFIRMS releasing graftling $V (and only then), Main runs, in this order:"
    print -r -- "  git -C $GM merge --ff-only dev"
    print -r -- "  git -C $GM tag -a v$V -m 'graftling $V (676)'"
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
    [[ $(a676 version-of $WG[1]) == $V ]]; ck $? "W graftling wheel version $V"
    a676 wheel-manifests $WG[1] $V; ck $? "W graftling wheel's __version__ and bundled manifests (dsh, pi, claude-plugin) all $V"
    a676 requires $WT8[1] $V; ck $? "W graphtraj wheel's Requires-Dist admits $V and excludes 0.12.0"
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
      TV=$SCR/tvenv TS=$WT RUNTMP=${${TMPDIR:-/tmp}:A}/adopt-676-T-$(date +%Y%m%dT%H%M%S)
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
      extra=(${(Q)${(z)${ADOPT676_PYTEST_ARGS:-}}}); (( $#extra )) && print -r -- "REHEARSAL: extra pytest args: $extra" | tee -a $O/run.txt
      print -r -- "$(date +%T) started (${ADOPT676_SHARDS:-6} shards; this process waits for them)"
      (cd $TS && clean env TMPDIR=$RUNTMP $TV/bin/python scripts/run_test_shards.py --shards ${ADOPT676_SHARDS:-6} --timeout 1500 --log-dir $O/shards -- -rA $extra > $O/suite.txt 2>&1 < /dev/null)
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
P) need_v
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
    a676 map $H $PP $PP/**/*(.D)
    if [[ -e $GEM/config.json ]]; then cp -p $GEM/config.json $PGEM/config.json; ck $? "P copy of $GEM/config.json (read only)"; else print -r -- "  $GEM/config.json absent: the prediction is a new one"; fi
    [[ -d $GEM/sidecars/$HID ]] && { mkdir -p $PGEM/sidecars && cp -Rp $GEM/sidecars/$HID $PGEM/sidecars/$PID; a676 map $RT $PV $PGEM/sidecars/$PID/*(.D); a676 map $H $PP $PGEM/sidecars/$PID/*(.D); }
    (cd $PP && clean $PV/bin/python -m graphtraj.runtimes.antigravity.host configuration --project $PP --write --gemini-config-dir $PGEM) > $RAW/P-configuration.txt 2>&1; ck $? "P the new product's Antigravity configuration --write (with its Sidecar) in the scratch project and gemini dir"
    clean $PV/bin/python -I $SD/a676.py exempt $PP/$CONFIG; ck $? "P exempt_tasks append on the scratch config"
    v=$(cd $PP && clean $PV/bin/graphtraj doctor 2>&1); print -r -- "$v" | head -20 | sed 's/^/  doctor: /'
    for f in $AGFILES $CONFIG; do [[ -f $PP/$f ]] && { mkdir -p $PRED/harness/${f:h}; cp -p $PP/$f $PRED/harness/$f; }; done
    cp -p $PGEM/config.json $PRED/gemini/config.json && mkdir -p $PRED/gemini/sidecars/$HID && cp -p $PGEM/sidecars/$PID/sidecar.json $PRED/gemini/sidecars/$HID/sidecar.json
    ck $? "P predicted ~/.gemini/config files: config.json and sidecars/$HID/sidecar.json"
    a676 map $PV $RT $PRED/**/*(.D)      # the scratch venv stands for .venv-runtime
    a676 map $PP $H $PRED/**/*(.D)
    a676 map $PID $HID $PRED/gemini/config.json
    for f in $AGFILES $CONFIG; do
      if [[ ! -f $H/$f ]]; then print -r -- "NEW       $f"; elif cmp -s $H/$f $PRED/harness/$f; then print -r -- "UNCHANGED $f"; else print -r -- "CHANGED   $f"; diff $H/$f $PRED/harness/$f | head -12 | sed 's/^/    /'; fi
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
I) need_v
  print -r -- "[I] THE USER, in a normal Terminal, after Main exited and with no agy running. Dialog: none (one Enter). Backup, then ONE pip install of both v$V wheels into $RT, the Antigravity configuration --write with the managed Sidecar into $GEM, exempt_tasks [\"516\"], doctor. Enter to continue, Ctrl-C to stop."
  read -r answer
  rm -f $RAW/I.started
  { [[ ! -e $BK ]] || { print -r -- "STOP: $BK exists; I never overwrites a backup. Tell Main."; exit 1; }
    [[ -f $RAW/W.ok && -f $RAW/T.ok && -f $RAW/P.ok && -d $PRED ]] && wheels || { print -r -- "STOP: W, T or P has not passed. Nothing changed."; exit 1; }
    (cd $SCR/wheels-$V && shasum -a 256 -c SHA256SUMS) || { print -r -- "STOP: wheels changed since W. Nothing changed."; exit 1; }
    guard || { print -r -- "STOP: production or agy is in use (above). Nothing changed; rerun I when it has ended."; exit 1; }
    HID=$(ls $PRED/gemini/sidecars)
    say "backup to $BK (kept until the user releases it)"
    mkdir -p $BK/tools $BK/files $BK/gemini && chmod 700 $BK && cp -p $THIS $SD/a676.py $BK/tools/ && print -r -- $H > $BK/tools/HARNESS && print -r -- $WT > $BK/tools/WORKTREE && print -r -- $HID > $BK/tools/SIDECAR || exit 1
    cp -Rp $RT $BK/venv && diff -rq $RT $BK/venv > /dev/null; ck $? "I venv copied to $BK/venv"
    : > $BK/absent.txt; for f in $AGFILES $CONFIG; do if [[ -f $H/$f ]]; then mkdir -p $BK/files/${f:h} && cp -p $H/$f $BK/files/$f; else print -r -- "harness $f" >> $BK/absent.txt; fi; done
    if [[ -f $GEM/config.json ]]; then cp -p $GEM/config.json $BK/gemini/config.json; else print -r -- "gemini config.json" >> $BK/absent.txt; fi
    if [[ -d $GEM/sidecars/$HID ]]; then mkdir -p $BK/gemini/sidecars && cp -Rp $GEM/sidecars/$HID $BK/gemini/sidecars/$HID; else print -r -- "gemini sidecars/$HID" >> $BK/absent.txt; fi
    print -r -- "absent before (R removes them): $(tr '\n' ';' < $BK/absent.txt)"
    print -r -- "before: $(prod)" > $BK/versions.txt; touch $BK/COMPLETE; print -r -- "backup COMPLETE: $BK"
    touch $BK/INSTALL-STARTED $RAW/I.started
    clean $RT/bin/python -m pip install --disable-pip-version-check --no-cache-dir --force-reinstall --no-deps --no-index $WG[1] $WT8[1]; ck $? "I one pip install of ${WG:t} and ${WT8:t}"
    (cd $H && clean $RT/bin/python -m graphtraj.runtimes.antigravity.host configuration --project $H --write) > $RAW/I-configuration.txt 2>&1; ck $? "I Antigravity configuration --project <Harness> --write (managed Sidecar into $GEM)"
    clean $RT/bin/python -I $SD/a676.py exempt $H/$CONFIG; ck $? "I task_graph.exempt_tasks [\"516\"] in $CONFIG (after the new graphtraj is installed)"
    v=$(cd $H && clean $RT/bin/graphtraj doctor 2>&1); r=$?; print -r -- "$v" | head -30 | sed 's/^/  doctor: /'; ck $r "I graphtraj doctor exit 0"
    pv=$(prod); [[ $pv == "graphtraj "*" | graftling $V" ]]; ck $? "I production: $pv"
    sp=$(site $RT); for w in $WG[1] $WT8[1]; do n=${${w:t}%%-*}; grep -qF "${w:t}" $sp/$n-*.dist-info/direct_url.json; ck $? "I $n installed from ${w:t}"; done
    pc=$(clean $RT/bin/python -m pip check --disable-pip-version-check 2>&1); ck $? "I pip check" "${pc[1,100]}"
    a676 compare $PRED/harness $H; ck $? "I every written Harness file equals P's prediction"
    a676 compare $PRED/gemini $GEM; ck $? "I config.json and the Sidecar equal P's prediction"
    print -r -- END-OF-STEP
  } 2>&1 | tee $RAW/I.txt
  settle $RAW/I.txt
  if (( ! OK )) && [[ -e $RAW/I.started ]]; then verdict I "" "zsh $BK/tools/steps.zsh R    (rollback; then tell Main)"; exit 1; fi
  verdict I "cd $H && claude --continue    (then Main runs: zsh $THIS done $V)" "tell Main (production unchanged: the install had not started)"
  ;;
done) need_v
  say "done Main, read only. Dialog: none."
  { wheels; pv=$(prod); [[ $pv == "graphtraj "*" | graftling $V" ]]; ck $? "done production: $pv"
    sp=$(site $RT); for w in $WG[1] $WT8[1]; do n=${${w:t}%%-*}; grep -qF "${w:t}" $sp/$n-*.dist-info/direct_url.json; ck $? "done $n from ${w:t}"; done
    clean $RT/bin/python -I -c 'import graftling.antigravity as a; a.NoticePush, a.AgentapiHandshake, a.run_sidecar; print("NoticePush, AgentapiHandshake, run_sidecar importable")'; ck $? "done graftling NoticePush and the handshake importable in production"
    clean $RT/bin/python -I $SD/a676.py exempt $H/$CONFIG | grep -q 'already present'; ck $? "done $CONFIG names task_graph.exempt_tasks [\"516\"]"
    (cd $H && clean $RT/bin/graphtraj doctor > $RAW/done-doctor.txt 2>&1); ck $? "done graphtraj doctor exit 0"
    (cd $H && clean $RT/bin/graphtraj task graph --view current > /dev/null 2>&1); ck $? "done public CLI graphtraj task graph --view current exit 0"
    out=$(cd $H && print -r -- '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}' | clean $RT/bin/graphtraj-mcp 2>/dev/null | tail -1)
    [[ $out == *'"subagents"'* && $out == *'"tasks"'* ]]; ck $? "done graphtraj-mcp initialize + tools/list names subagents and tasks"
    HID=$(ls $PRED/gemini/sidecars); cmd=$(clean $RT/bin/python -I -c 'import json, sys; print(json.load(open(sys.argv[1]))["command"])' $GEM/sidecars/$HID/sidecar.json 2>&1)
    [[ -x $cmd && $cmd == $RT/* ]]; ck $? "done the Sidecar $HID runs $cmd (production's Python, executable)"
    a676 compare $PRED/harness $H && a676 compare $PRED/gemini $GEM; ck $? "done the written files still equal P's prediction"
    [[ -e $BK/COMPLETE ]]; ck $? "done backup kept: $BK"
    print -r -- END-OF-STEP
  } 2>&1 | tee $RAW/done.txt
  settle $RAW/done.txt
  verdict done "none: Task 676 adoption complete (backup $BK stays until the user releases it; rollback: zsh $BK/tools/steps.zsh R). The Sidecar starts with the next agy launch." "report this output to the team"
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
