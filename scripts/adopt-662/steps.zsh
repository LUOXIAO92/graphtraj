#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 662 Main-run steps: adopt GraphTraj dev 4c33c112 (661's default task_graph `current` view) into production.
# Only the graphtraj wheel changes; graftling stays 0.12.0 (v0.12.0 = 84795a34, 660's wheels-0.12.0): no release, no
# push of graftling or GraphTraj, no tag, no PyPI. Dispatch: Worldline user-decision 20261129T230429.588448+0900.
# The live Claude Main's completion check stays PAUSED (the user's request): no step calls bind_main_finalize or a
# resume, or writes the Main's binding; 00 snapshots its user_pause and summary_issue, and I, Mr and done require
# them unchanged. Nothing here starts agy or Antigravity.
# Run one step at a time:  zsh <this file> <STEP>     ONE ordered list:
#   00 -> B -> GR (reuses 661's full suite on exactly TARGET; G is the fallback, ending with `GR g`) -> V -> Mpre
#   -> [Main tells the USER] USER /exit Main -> I (USER, Terminal) -> USER `cd <Harness> && claude --continue`
#   -> M (Main ends its turn after M[b]) -> Mr -> N -> Nr -> done.
#   Rollback: R (Main asks the USER first; the USER /exits Main), run from the backup's own copy.
#   A failed I that R rolled back: I0 -> Mpre -> USER /exit + I -> claude --continue -> M -> ... -> done.
# I installs ONLY the graphtraj wheel (git archive TARGET) in ONE pip --force-reinstall --no-deps --no-index call,
# then writes ONLY through the product: the Claude host's configuration --write and GraphTraj's Antigravity host
# configuration --project <Harness> --write. V predicts every file both write by running the same two commands of the
# NEW wheel in a scratch project; I requires the result to equal that prediction.
# Login: the Claude login the user approved, named in Task 662's definition (production adoption), for 00's probe
# and N; Main's own running Session carries M. No network beyond Claude.
# Credentials: every started process gets an ALLOWLIST environment (clean(): HOME USER PATH TERM TMPDIR LANG and the
# step's own VAR=value); cred_guard STOPs if any *_API_KEY, *_TOKEN, *_BASE_URL or *_AUTH* name is in it (names only).
# Rehearsal only (Engineer; Main leaves all of these unset): ADOPT662_H, ADOPT662_WT, ADOPT662_STUB, ADOPT662_PROJECTS,
# ADOPT662_VPROJECT, ADOPT662_OUT, ADOPT662_SCRATCH, ADOPT662_G661, ADOPT662_GWAIT, ADOPT662_PYTEST_ARGS,
# ADOPT662_CLEAN_EXTRA.
# No zsh special parameter name is used as a variable (path is used only as zsh's PATH array, as 593-660).
emulate -L zsh
setopt pipe_fail no_unset no_bg_nice
TASKDIR=662-production-adoption-661
TASK_ID=662
THIS=${0:A}
SD=${0:A:h}
# The Harness and this Worktree: from the Worktree's location (<Harness>/.graphtraj/core/worktrees/<name>), or, for R
# run from the backup's own copy, from the HARNESS and WORKTREE files I writes beside it.
if [[ -f $SD/HARNESS && -f $SD/WORKTREE ]]; then H0=$(<$SD/HARNESS) WT0=$(<$SD/WORKTREE)
else WT0=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel 2>/dev/null); H0=${WT0:h:h:h:h}; fi
H=${ADOPT662_H:-$H0}                                # the Harness (production)
WT=${ADOPT662_WT:-$WT0}                             # this Task Worktree
S593=$WT/scripts/adopt-593                          # reused by path: adopt_tree.py, pkgdiff532.py, onegraft.py, rec593.py, ...
S616=$WT/scripts/adopt-616                          # reused by path: p616.py (Mr's ToolSearch INFO lines)
S617=$WT/scripts/adopt-617                          # reused by path: q617.py mcp
S660=$WT/scripts/adopt-660                          # reused by path: ag660.py (Antigravity file list helpers are not needed)
X661=$WT/scripts/verify-661                         # reused by path: x661.py (661's default-view rule and record reading)
STEP=${1:-}
IDS=("${(@)argv[2,-1]}")                            # GR: 'g' judges this Task's own G record; suite-base: node ids
DECISION=20261129T230429.588448+0900                # the user's decision: clean the old backups, install the new production
LOGIN_NOTE="the Claude login the user approved, named in Task 662's definition (production adoption)"
path=($HOME/.local/bin /opt/homebrew/bin $path)     # claude and node (the USER's usual installs)
[[ -n ${ADOPT662_STUB:-} ]] && path=($ADOPT662_STUB $path)   # rehearsal only: stub claude/ps first
CONDA=$HOME/miniconda3/bin/python3.13               # read only; builds the wheel, runs the helpers with -I
# ---- GraphTraj and production ----
TARGET=4c33c1126bbb05c819ec1ffe2aed3ec10496f9f9     # GraphTraj dev with 661 (correction 2); production after I
OLDT=1cfc1a80da23fd642bd7d6541b363549ce776deb       # production graphtraj now (660's wheel); R's graphtraj
TOLDSHA=9f01550665cf2bbfc333bee185899fb96f77cf34db720151caf730008356e8f3  # 660's graphtraj wheel (wheels-1cfc1a80)
GLSHA=55d941007e026aa66f9cd48979976b31873a685548c04a6c1c18d69dc4eb4e76    # 660's graftling 0.12.0 wheel (kept)
GCOMMIT=84795a34af07b1ea62972cda3676b41b48bb5e48    # graftling v0.12.0
GTAG=v0.12.0
GVERSION=0.12.0
GTVERSION=0.1.0
RANGE='graftling<0.13,>=0.12.0'                     # graphtraj's Requires-Dist on graftling (unchanged since 660)
STATE=$H/.graphtraj/core/state
T660=660-antigravity-release-and-adoption
T661=661-task-graph-current-view-folds-root-history
WT0G=$STATE/tasks/$T660/adoption/wheels-${OLDT[1,8]}    # production's graphtraj wheel now (660)
WG=$STATE/tasks/$T660/adoption/wheels-$GVERSION     # production's graftling wheel (660); unchanged by I
AD=$STATE/tasks/$TASKDIR/adoption
NT=$AD/wheels-${TARGET[1,8]}                        # the graphtraj wheel V and I install (B writes it)
G661=${ADOPT662_G661:-$STATE/tasks/$T661/realhost/G-20261129T223510}   # 661's full suite on exactly TARGET (GR reuses it)
D516=$STATE/tasks/516-low-priority-flaky-tests      # known flaky tests: 516's CURRENT definition via its task.yml
SCR=${ADOPT662_SCRATCH:-$H/tmp/662}
TSRC=$SCR/tsrc                                      # git archive TARGET (B; I's manuals)
WHL=$SCR/wheel
BK=$SCR/backup
VV=$SCR/vvenv                                       # V's scratch venv: the NEW graphtraj wheel + 660's graftling wheel
VPP=$SCR/vpredict                                   # V's scratch project: production's files, then the product's output
VPRED=$AD/vpred                                     # V's prediction (Harness paths again); I compares every file with it
R=${ADOPT662_OUT:-$STATE/tasks/$TASKDIR/realhost/main-raw}
RT=$H/.venv-runtime
VPROJ=${ADOPT662_VPROJECT:-/private/tmp/vproject-662}   # isolated project for the real MCP and Codex entries (graphtraj setup)
PDIR=$H/.claude/skills/graphtraj-claude-host
HOSTCFG=$H/.graphtraj/claude-host/config.json
ENTRIES=($H/.mcp.json $H/.claude/settings.local.json $HOSTCFG)
SETTINGS=$H/.claude/settings.local.json
AGDIR=$H/.agents/plugins/graphtraj
AGHOST=$H/.graphtraj/antigravity-host
AGFILES=($AGDIR/plugin.json $AGDIR/mcp_config.json $AGDIR/hooks.json $AGHOST/config.json)
SKILLS=$H/.agents/skills                            # never touched: fingerprinted before and after I
RUNNER=$($RT/bin/python -I -c 'import sys; from pathlib import Path; from graphtraj.workspace.runner_project import discover_runner_directory as d; print(d(Path(sys.argv[1])))' $H 2>/dev/null)   # the product's Runner directory
[[ -n $RUNNER ]] || RUNNER=$H/.graphtraj/core/runner
SESS=$H/.graphtraj/swarm/sessions
PROJECTS=${ADOPT662_PROJECTS:-$HOME/.claude/projects/${H//\//-}}
MODEL=claude-opus-5-5
CHILD=n662
DONEWORD=DONE-662
SUITEIDS=$WT/scripts/verify-581/suiteids.py
MAIN=$(cat $SCR/main.session 2>/dev/null)

next() { print -- "\n==> next (paste as is): $*"; }
say()  { print -- "\n### $*"; }
summary() { print -- "\n----- summary for Main ($1) -----"; shift; print -l -- "$@"; print -- "-----"; }
clean() { env -i HOME=$HOME USER=${USER:-} PATH=${(j.:.)path} TERM=${TERM:-xterm} TMPDIR=${TMPDIR:-/tmp} LANG=${LANG:-en_US.UTF-8} ${=ADOPT662_CLEAN_EXTRA:-} "$@"; }
cred_guard() {
  local names; names=$(clean env | cut -d= -f1 | grep -E '_API_KEY$|_TOKEN$|_BASE_URL$|_AUTH' | tr '\n' ' ')
  [[ -z $names ]] || { print -r -- "STOP: credential-like names in the clean environment: $names"; exit 97; }
}
cred_guard
gg() { clean git "$@"; }                            # every git call: allowlist environment
ck() { [[ $1 == 0 ]] && print -r -- "CHECK 662 $2: PASS${3:+ ($3)}" || print -r -- "CHECK 662 $2: FAIL${3:+ ($3)}"; }   # $1 = 0 for pass
helper() { [[ -f $SD/$1 ]] && print -r -- $SD/$1 || print -r -- $S593/$1; }   # R runs from $BK/tools with its own copies
tree() { clean $CONDA -I $(helper adopt_tree.py) "$@"; }
v662() { clean $CONDA -I $(helper v662.py) "$@"; }            # stdlib parts
v662y() { clean $RT/bin/python -I $(helper v662.py) "$@"; }   # parts that read YAML (production's python, read only)
site() { local s=($RT/lib/python*/site-packages(N)); print -r -- ${s[1]:-$RT/lib/python3.13/site-packages}; }
claude_bin() { command -v claude || print -r -- $HOME/.local/bin/claude; }
cv() { local C=$(claude_bin); print -r -- "claude: $C -> ${C:A} | version: $(clean $C --version 2>&1 | head -1) | recorded at 00: $(cat $SCR/cc.version 2>/dev/null || print none)"; }
need_main() { [[ -n $MAIN ]] || { print "STOP: no $SCR/main.session (Main's Session id): run 00 first"; exit 1; }; }
yml() { local f=$1 k=$2; print -r -- ${${${(M)${(f)"$(cat $f 2>/dev/null)"}:#${k}: *}#${k}: }//[\'\"]/}; }   # one top-level scalar
cdef_of() { local d=$1 c; c=$(yml $d/task.yml current_definition); print -r -- ${c:+$d/$c}; }   # current definition file
KNOWN516=$(cdef_of $D516)
check_tmp() {
  case ${${TMPDIR:-/tmp}:A}/ in ${H:A}/*) print "STOP: TMPDIR ${TMPDIR:-/tmp} is inside the Harness"; return 1 ;; esac
  print -r -- "TMPDIR=${TMPDIR:-/tmp} (outside the Harness)"
}
prod_versions() { clean $RT/bin/python -I -c 'import importlib.metadata as m; print(m.version("graphtraj"), m.version("graftling"))' 2>&1; }
direct_urls() {  # sets DGT and DGL from production's dist-info
  local sp=$(site); DGT=$(cat $sp/graphtraj-$GTVERSION.dist-info/direct_url.json 2>/dev/null); DGL=$(cat $sp/graftling-$GVERSION.dist-info/direct_url.json 2>/dev/null)
  print -r -- "graphtraj direct_url: ${DGT:-none}"; print -r -- "graftling $GVERSION direct_url: ${DGL:-none}"
}
gl_fp() { v662 glfp $(site); }                      # graftling's RECORD, direct_url and package files
outside_allowed() { grep -v '^scripts/adopt-662/'; }   # stdin: paths; prints the others
product_guard() {  # TARGET is GraphTraj dev's commit with 661; HEAD differs from TARGET only under scripts/adopt-662/; clean
  local head other dirty
  head=$(gg -C $WT rev-parse HEAD); other=$(gg -C $WT diff --name-only $TARGET HEAD 2>&1 | outside_allowed)
  dirty=$(gg -C $WT status --porcelain -- . ':!scripts/adopt-662/rehearsal' 2>&1)
  print -r -- "product guard: HEAD $head | TARGET ${TARGET[1,8]} an ancestor: $(gg -C $WT merge-base --is-ancestor $TARGET HEAD 2>/dev/null && print yes || print no) | changes since ${TARGET[1,8]} outside scripts/adopt-662/: ${${other//$'\n'/ }:-none} | uncommitted (rehearsal outputs excepted): ${${dirty//$'\n'/ }:-none}"
  gg -C $WT merge-base --is-ancestor $TARGET HEAD && [[ -z $other && -z $dirty ]]
}
marker661() {  # $1 = label, $2 = an installed or unpacked graphtraj package dir: 661's default view code is in it
  local h c t
  h=$(grep -cF 'graph["history"] = {' $2/graph/task_graph.py 2>/dev/null) c=$(grep -cF 'coarse = {key for key in shown & roots' $2/graph/task_graph.py 2>/dev/null)
  t=$(grep -cF 'finished top-level Tasks are only counted in history' $2/interfaces/tools.py 2>/dev/null)
  print -r -- "  661 marker in $2: graph/task_graph.py history item x${h:-0}, coarse finished roots x${c:-0} | interfaces/tools.py description x${t:-0}"
  (( ${h:-0} == 1 && ${c:-0} == 1 && ${t:-0} == 1 ))
  ck $? "$1 661's default view code (coarse finished top-level Tasks, history) is in $2"
}
oldbks() { local b; for b in $H/tmp/*/backup(N/); do [[ ${b:A} == ${BK:A} ]] || print -r -- $b; done; }   # rollbacks the user keeps
oldbk_report() {  # $1 = label: every <Harness>/tmp/*/backup other than 662's (never written); one fingerprint line each
  local b; local -a l=(${(f)"$(oldbks)"})
  (( $#l )) || { print -r -- "  $1 other backups under $H/tmp: none"; return 0; }
  for b in $l; do print -r -- "  $1 kept backup $b: $([[ -e $b/COMPLETE ]] && print COMPLETE || print 'no COMPLETE') | top-level mtime $(stat -f '%m' $b) | entries $(find $b -maxdepth 2 2>/dev/null | wc -l | tr -d ' ')"; done
}
other_suites() {  # test runs of anyone; exit 2 when ps cannot list (never read as "no other suite")
  local listed
  if ! listed=$(ps -axww -o pid=,command= 2>&1) || [[ -z $listed ]]; then print -r -- "ps cannot list processes (${listed[1,160]})"; return 2; fi
  print -r -- $listed | grep -E 'run_test_shards|-m pytest' | grep -vE 'grep -E|other_suites'
  return 0
}
# 593-660's strict guard: BLOCKING = a live process naming $RT/, Main's host config or Main's Session id; budget timers
# and zombies are listed, never blocking; nothing is ever signalled. Return 2 when ps cannot list. I and R use it.
guard() {
  local listing line words hits=() timers=() zombies=0
  listing=$(ps -axww -o pid=,stat=,etime=,command= 2>&1) || { print "guard: ps cannot list processes; run this step in a normal Terminal"; return 2; }
  for line in ${(f)listing}; do
    words=(${=line}); [[ ${words[1]} == $$ ]] && continue
    [[ ${words[2]} == *Z* ]] && { zombies=$(( zombies + 1 )); continue; }
    [[ $line == *"-m graphtraj.execution.budget_idle_timer"* ]] && { timers+=("${line[1,200]}"); continue; }
    [[ $line == *"$RT/"* || $line == *"$HOSTCFG"* || ( -n $MAIN && $line == *"$MAIN"* ) ]] && hits+=("${line[1,200]}")
  done
  print "guard: budget_idle_timer processes (NON-BLOCKING, never signalled): ${#timers}"; (( ${#timers} )) && print -l -- "  "$timers
  print "guard: zombies (information): $zombies"
  (( ${#hits} == 0 )) && { print "guard: BLOCKING 0 (no process uses $RT)"; return 0; }
  print "guard: BLOCKING ${#hits} (processes using $RT or Main ${MAIN:-?}; wait for them, never kill):"; print -l -- "  "$hits
  return 1
}
# 660 correction 1's a_guard (Mpre): guard with ONE exception, printed as information: the live Claude Main's own MCP
# host, exactly "$RT/bin/python -m graphtraj.runtimes.claude.host serve --config $HOSTCFG" whose parent is a claude
# process (and that parent). Only a single such host is exempt; a second one blocks, as does every other process
# naming $RT/, $HOSTCFG or Main's id. Budget timers stay non-blocking. Return 2 when ps cannot list.
a_guard() {
  local listing line words cmd pcmd pfirst hostpid= hostppid= hits=() timers=() zombies=0 cand=()
  local -A cmdof
  listing=$(ps -axww -o pid=,ppid=,stat=,command= 2>&1) || { print "a_guard: ps cannot list processes; run this step in a normal Terminal"; return 2; }
  for line in ${(f)listing}; do words=(${=line}); (( $#words >= 4 )) && cmdof[${words[1]}]="${(j: :)words[4,-1]}"; done
  for line in ${(f)listing}; do
    words=(${=line}); (( $#words >= 4 )) || continue; cmd="${(j: :)words[4,-1]}"
    [[ $cmd == "$RT/bin/python -m graphtraj.runtimes.claude.host serve --config $HOSTCFG" ]] || continue
    pcmd=${cmdof[${words[2]}]:-} pfirst=${${(z)pcmd}[1]:-}
    [[ ${pfirst:t} == claude || $pfirst == */claude/versions/* ]] && cand+=("${words[1]} ${words[2]}")
  done
  (( $#cand == 1 )) && { hostpid=${${=cand[1]}[1]} hostppid=${${=cand[1]}[2]}; }
  for line in ${(f)listing}; do
    words=(${=line}); (( $#words >= 4 )) || continue; [[ ${words[1]} == $$ ]] && continue
    [[ ${words[3]} == *Z* ]] && { zombies=$(( zombies + 1 )); continue; }
    cmd="${(j: :)words[4,-1]}"
    [[ $cmd == *"-m graphtraj.execution.budget_idle_timer"* ]] && { timers+=("${line[1,200]}"); continue; }
    [[ $cmd == *"$RT/"* || $cmd == *"$HOSTCFG"* || ( -n $MAIN && $cmd == *"$MAIN"* ) ]] || continue
    [[ -n $hostpid && ( ${words[1]} == $hostpid || ${words[1]} == $hostppid ) ]] && continue
    hits+=("${line[1,200]}")
  done
  print "a_guard: budget_idle_timer processes (NON-BLOCKING, never signalled): ${#timers}"; (( ${#timers} )) && print -l -- "  "$timers
  print "a_guard: zombies (information): $zombies"
  if [[ -n $hostpid ]]; then print -r -- "a_guard: the live Claude Main's own host (NON-BLOCKING, information): pid $hostpid, parent $hostppid: ${cmdof[$hostppid][1,120]}"
  else print -r -- "a_guard: Claude Main host serving $HOSTCFG with a claude parent: ${#cand} found (exactly one is exempt; ${#cand} > 1 exempts none)"; fi
  (( ${#hits} == 0 )) && { print "a_guard: BLOCKING 0 (nothing else uses $RT)"; return 0; }
  print "a_guard: BLOCKING ${#hits} (processes using $RT, $HOSTCFG or Main ${MAIN:-?} other than the live Main's own host; wait for them, never kill):"; print -l -- "  "$hits
  return 1
}
detect_main() {  # the Claude Main: parent of the host serving $HOSTCFG (argv --resume/--session-id), else the newest transcript
  local hit words pp cmd id="" t
  hit=$(ps -axww -o pid=,ppid=,command= 2>/dev/null | grep -F -- "$HOSTCFG" | grep -F -- ' serve ' | head -1)
  words=(${=hit}); pp=${words[2]:-}
  if [[ -n $pp ]]; then
    cmd=$(ps -ww -o command= -p $pp 2>/dev/null); print -r -- "host pid ${words[1]}, parent $pp: ${cmd[1,160]}" >&2
    id=$(print -r -- "$cmd" | grep -oE -- '--(resume|session-id)[ =][0-9a-f-]{36}' | grep -oE '[0-9a-f-]{36}$' | head -1)
  else print -r -- "no host serving $HOSTCFG found by ps" >&2; fi
  if [[ -z $id ]]; then t=($PROJECTS/*.jsonl(N.om[1])); [[ -n ${t[1]:-} ]] && { id=${t[1]:t:r}; print -r -- "source: newest transcript ${t[1]:t}" >&2; }; fi
  print -r -- $id
}
members_idle() {  # $1 = phase. STOP while a member Worker or swarm batch runs; Mpre adds a_guard, I and R the strict guard
  local listing; listing=$(ps -axww -o pid=,etime=,command= 2>&1) || { print "STOP: ps cannot list processes"; return 2; }
  local -a workers=(${${(f)"$(print -r -- $listing | grep -E -- '-m graphtraj\.execution\.runner_worker|-m graphtraj\.teams\.team_round' | grep -v -- 'grep -E')"}:#})
  print -r -- "members_idle [$1]: Task $TASK_ID's Leader and Engineer must have ended their turns; member Workers and swarm batches running now: ${#workers}"
  (( ${#workers} )) && { print -l -- "  "${^workers[1,12]}; return 1; }
  if [[ $1 == Mpre ]]; then a_guard || return 1
  elif [[ $1 != 00 ]]; then guard || return 1; fi
  print -r -- "members_idle [$1]: no member execution is active: PASS"
}
vproject_init() {  # $1 = graphtraj command: an isolated project with its own git and .graphtraj (setup), never the Harness
  mkdir -p $VPROJ
  [[ -d $VPROJ/.git ]] || gg -C $VPROJ init -q --initial-branch=main || return 1
  if ! gg -C $VPROJ rev-parse -q --verify HEAD > /dev/null; then
    print -r -- "# 662 scratch project" > $VPROJ/README.md
    gg -C $VPROJ add README.md && gg -C $VPROJ -c user.name=662 -c user.email=662@invalid commit -qm "Initial source" || return 1
  fi
  if ! { [[ -e $VPROJ/.graphtraj/core/config.yml || -e $VPROJ/.graphtraj/config.yml ]] && gg -C $VPROJ rev-parse -q --verify refs/heads/dev > /dev/null; }; then
    (cd $VPROJ && print -r -- y | clean $1 setup) > /dev/null || return 1
  fi
}
mcp_probe() {  # $1 = label, $2 = venv: tools/list exactly subagents, tasks; 'agents' unknown (mcp593.py); discover intent (617)
  (cd ${TMPDIR:-/tmp} && clean $2/bin/python -I $(helper mcp593.py) $1 $VPROJ $2/bin/graphtraj-mcp); ck $? "$1 graphtraj-mcp tools/list is exactly subagents, tasks and 'agents' is unknown (mcp593.py above)"
  (cd ${TMPDIR:-/tmp} && clean $2/bin/python -I $S617/q617.py mcp $1 $VPROJ $2/bin/graphtraj-mcp); ck $? "$1 617's q617.py mcp: discover 'start an agent' = [create], 'list models' finds models"
}
codex_hook_check() {  # $1 = venv: the Codex hooks entry names this venv's python and answers a neutral event with {} (no login)
  local P=$1/bin/python out cmd
  out=$(cd $VPROJ && clean $P -I -m graphtraj.runtimes.codex.stop_hook --configuration 2>&1)
  cmd=$(print -r -- "$out" | clean $CONDA -I -c 'import json,sys; d=json.load(sys.stdin); print(sorted({h["command"] for e in d["hooks"].values() for g in e for h in g["hooks"]}), sorted(d["hooks"]))' 2>&1)
  print -r -- "Codex hooks entry configuration: $cmd"
  [[ $cmd == *"'$P -m graphtraj.runtimes.codex.stop_hook'"*"'SessionEnd', 'SessionStart', 'Stop'"* ]]; ck $? "Codex hooks entry of $1 names its python for SessionStart/Stop/SessionEnd"
  out=$(print -r -- '{"hook_event_name":"Probe662","session_id":"probe-662","cwd":"'$VPROJ'"}' | (cd $VPROJ && clean $P -I -m graphtraj.runtimes.codex.stop_hook) 2>&1)
  [[ $out == '{}' ]]; ck $? "Codex hooks entry of $1 runs (neutral event answers {})" "${out[1,200]}"
}
manuals_check() {  # $1 = label, $2 = installed manuals tree: == the archive's, EXACTLY the .claude/.cc-writes marker tolerated (612)
  local d m=$2/.claude line
  local -a inside
  d=$(diff -r $TSRC/manuals $2 2>&1)
  if [[ -d $m && ! -L $m && -d $m/.cc-writes && ! -L $m/.cc-writes ]]; then
    inside=(${(f)"$(cd $m && find . -mindepth 1 2>&1)"})
    if [[ ${(j: :)inside} == ./.cc-writes ]]; then
      line="Only in $2: .claude"
      d=$(print -r -- "$d" | grep -vxF -- "$line")
      print -r -- "INFO 662 $1 tolerated in $2: .claude/.cc-writes (empty), the Claude Code sandbox write marker (612; not a product file)"
    fi
  fi
  print -r -- "diff -r archive manuals vs $2 (the marker excepted): ${${d//$'\n'/ | }[1,300]:-none}"
  [[ -z $d ]]; ck $? "$1 share/graphtraj/manuals equals git archive ${TARGET[1,8]}'s manuals ($(find $2 -type f ! -path "$2/.claude/*" 2>/dev/null | wc -l | tr -d ' ') product files)"
}
ag_restored() {  # $1 = label: the Antigravity host files and directories are as the backup recorded them (R, I0)
  local f bad=""
  for f in ${(f)"$(<$BK/ag-absent.txt)"}; do [[ -e $H/$f ]] && bad="$bad $f(present)"; done
  for f in $BK/ag/**/*(N.); do cmp -s $f $H/${f#$BK/ag/} || bad="$bad ${f#$BK/ag/}(differs)"; done
  for f in ${(f)"$(<$BK/ag-absent-dirs.txt)"}; do [[ -e $H/$f ]] && bad="$bad $f/(present)"; done
  print -r -- "Antigravity host files against the backup: ${bad:- as recorded}"
  [[ -z $bad ]]; ck $? "$1 the Antigravity host files are as before I (absent ones absent, present ones byte-identical)" "${bad# }"
}
binding_dir() { print -r -- $RUNNER/main-sessions/finalize_$(print -rn -- "claude:$MAIN" | shasum -a 256 | cut -d' ' -f1); }
pause_now() { v662y pause $(binding_dir)/session.yml; }
pause_check() {  # $1 = label: the Main's user_pause and summary_issue equal 00's snapshot (never written by any step)
  local now; now=$(pause_now)
  print -r -- "the Claude Main's binding $(binding_dir)/session.yml now: $now | at 00: $(cat $SCR/pause-00.txt 2>/dev/null || print 'NO SNAPSHOT')"
  [[ -s $SCR/pause-00.txt && $now == $(<$SCR/pause-00.txt) && $now == *'"paused": true'* ]]
  ck $? "$1 the Main's completion check is still PAUSED with 00's user_pause and summary_issue (unchanged)"
}
sr_classify() {  # $1 = G record. Sets SR_NEW, SR_ANY, SR_IDS; writes $R/new-ids.txt (every ABNORMAL line read)
  local rec=$1 line t id timeouts=0; SR_NEW=0; SR_ANY=0; SR_IDS=()
  print -r -- "516 current definition (task.yml current_definition): $KNOWN516"
  print -r -- "known non-blocking ids: ONLY those in 516's current definition"
  [[ -f $KNOWN516 ]] || { print -r -- "STOP: cannot read 516's current definition"; SR_NEW=1; return 1; }
  local -a logs=($rec/shards/*.log(N.)); (( $#logs )) || logs=($rec/suite.txt)
  for id in ${(f)"$(clean $CONDA -I $SUITEIDS ids $logs)"}; do
    SR_ANY=1; t=${id%%\[*}
    if grep -qF -- "${t##*::}" $KNOWN516; then print -r -- "  known (516): $id"
    else print -r -- "  NEW: $id"; SR_NEW=1; SR_IDS+=$id; fi
  done
  (( SR_ANY )) || print "  (no FAILED/ERROR lines)"
  for line in ${(f)"$(grep -E '^ABNORMAL ' $rec/suite.txt)"}; do
    case $line in
      *': exit 1') ;;
      *': exit 5') grep -q '^REHEARSAL' $rec/run.txt && print -r -- "  rehearsal filter, nothing collected: $line" || { print -r -- "  ABNORMAL shard (NEW): $line"; SR_NEW=1; } ;;
      *'timed out after '*) print -r -- "  ABNORMAL shard TIMED OUT (NEW): $line"; SR_NEW=1; timeouts=$(( timeouts + 1 )) ;;
      *) print -r -- "  ABNORMAL shard (NEW): $line"; SR_NEW=1 ;;
    esac
  done
  print -r -- "  shard timeouts ('timed out after' lines): $timeouts"
  print -l -- $SR_IDS > $R/new-ids.txt
}
grec() { print -r -- ${$(print -l $AD/G-*(N/om[1])):-$AD/G-none}; }   # newest own G record (fallback)
nr_read() {  # 593's nr_read (its Python, read from adopt-593/steps.zsh and run as is, with the child's done word)
  clean $CONDA -I -c 'import sys
src = open(sys.argv[1]).read()
body = src.split("<<" + chr(39) + "PY2" + chr(39) + "\n", 1)[1].split("\nPY2\n", 1)[0].replace("DONE-593", sys.argv[2])
sys.argv = ["nr_read"] + sys.argv[3:]
exec(compile(body, "adopt-593 nr_read", "exec"))' $S593/steps.zsh $DONEWORD $H $SESS $TASKDIR $R $CHILD
}
main_transcripts() {  # $1 = epoch file: Main's transcript plus any transcript written after it
  local -a found=($PROJECTS/$MAIN.jsonl(N) ${(f)"$(find $PROJECTS -maxdepth 1 -name '*.jsonl' -newer $1 2>/dev/null)"})
  print -l -- ${(u)found:#}
}
gr_passed() { [[ -e $R/GR.ok ]] && grep -q "^RESULT 662 G/GR: PASS" $R/GR.txt 2>/dev/null; }
passed() { [[ -s $R/$1.txt ]] && grep -q "^CHECK 662 $1 " $R/$1.txt && ! grep -q "^CHECK 662 $1 .*: FAIL" $R/$1.txt; }
PAUSED_TEXT="While paused, 655's Stop hook (runtimes/claude/stop_hook.py) still runs at every Main turn end: it appends one line to the binding's stop-events.jsonl (_retain), then check_main_finalize returns without a checker: no_task_result yields to the pause, and the Claude adapter's check() returns None when user_pause.paused is true. Before that it may record an earlier, unrecorded check as ended (_recover_stale_checks). So no new checks/<child> directory is created, no model runs, nothing is shown and Main is not continued. Only a pause change through bind_main_finalize (which no step calls) would resume the checks."

case $STEP in
00) print "[00] Main. Read only, apart from creating $SCR (main.session, cc.version, pause-00.txt, checks-00.txt, graftling-00.txt, oldbk-00.txt, the probe's stream). Login: yes, one claude -p probe with $LOGIN_NOTE. Network: Claude only. Dialog: none."
  { mkdir -p $SCR $R || exit 1
    ck $([[ -n ${ZSH_VERSION:-} ]]; print $?) "00 runs under zsh" "zsh $ZSH_VERSION"
    check_tmp; ck $? "00 TMPDIR outside the Harness"
    say "GraphTraj: TARGET, dev and this Worktree's HEAD"
    dev=$(gg -C $WT rev-parse -q --verify refs/heads/dev); print -r -- "TARGET $TARGET | GraphTraj dev ${dev:-NOT FOUND} | HEAD $(gg -C $WT rev-parse HEAD)"
    [[ $dev == $TARGET ]]; ck $? "00 GraphTraj dev is TARGET ${TARGET[1,8]} (661 correction 2)" "${dev:-none}"
    product_guard; ck $? "00 HEAD differs from TARGET only under scripts/adopt-662/ and is clean"
    print -r -- "graphtraj changes ${OLDT[1,8]} (production) .. ${TARGET[1,8]} under src, manuals, pyproject.toml (information): $(gg -C $WT diff --name-only $OLDT $TARGET -- src manuals pyproject.toml | tr '\n' ' ')"
    say "production $RT (read only)"
    pv=$(prod_versions); print -r -- "production graphtraj graftling: $pv"; direct_urls
    [[ $pv == "$GTVERSION $GVERSION" && $DGT == *"$WT0G/graphtraj-$GTVERSION-"*.whl* && $DGT == *$TOLDSHA* && $DGL == *"$WG/graftling-$GVERSION-"*.whl* && $DGL == *$GLSHA* ]]
    ck $? "00 production is graphtraj $GTVERSION from 660's wheels-${OLDT[1,8]} (sha256 ${TOLDSHA[1,8]}) + graftling $GVERSION from 660's wheels-$GVERSION (sha256 ${GLSHA[1,8]})"
    (cd $WT0G && shasum -a 256 -c SHA256SUMS > /dev/null 2>&1) && [[ $(shasum -a 256 $WT0G/graphtraj-$GTVERSION-*.whl(N) | cut -d' ' -f1) == $TOLDSHA && $(<$WT0G/COMMIT) == $OLDT ]]
    ck $? "00 660's wheels-${OLDT[1,8]} (R's graphtraj) verifies (SHA256SUMS, sha256, COMMIT)"
    (cd $WG && shasum -a 256 -c SHA256SUMS > /dev/null 2>&1) && [[ $(shasum -a 256 $WG/graftling-$GVERSION-*.whl(N) | cut -d' ' -f1) == $GLSHA && $(<$WG/COMMIT) == "$GTAG $GCOMMIT" ]]
    ck $? "00 660's wheels-$GVERSION (graftling, kept) verifies (SHA256SUMS, sha256, COMMIT $GTAG ${GCOMMIT[1,8]})"
    gl_fp | tee $SCR/graftling-00.txt
    pc=$(clean $RT/bin/python -m pip check --disable-pip-version-check 2>&1); ck $? "00 production pip check" "${pc[1,120]}"
    [[ -x $RT/bin/subagents && -x $RT/bin/subagents-mcp && -x $RT/bin/graphtraj-mcp ]]; ck $? "00 production bin has subagents, subagents-mcp, graphtraj-mcp"
    say "the Claude host, Codex and the Antigravity plugin at the Harness root (present; I rewrites them only through the product)"
    ok=0; for f in $PDIR/.claude-plugin/plugin.json $PDIR/hooks/hooks.json $PDIR/hooks/host_context.mjs $ENTRIES; do [[ -f $f ]] || { ok=1; print -r -- "  missing: $f"; }; done
    ck $ok "00 the Claude hook copy (3 files), .mcp.json, settings.local.json and claude-host/config.json are present"
    shasum -a 256 $PDIR/hooks/host_context.mjs $PDIR/hooks/hooks.json $PDIR/.claude-plugin/plugin.json $ENTRIES $AGFILES 2>&1 | sed 's/^/  /'
    st=$(clean $CONDA -I -c 'import json, sys
d = json.load(open(sys.argv[1]))
print(" | ".join(h["command"] for e in d.get("hooks", {}).get("Stop", []) for h in e.get("hooks", [])))' $SETTINGS 2>&1)
    print -r -- "settings.local.json Stop hook(s): $st"
    [[ $st == *"$RT/bin/python -m graphtraj.runtimes.claude.stop_hook"* ]]; ck $? "00 655's Stop hook is in settings.local.json (production's python -m graphtraj.runtimes.claude.stop_hook)"
    mc=$(clean $CONDA -I -c 'import json, sys; s = json.load(open(sys.argv[1]))["mcpServers"]["graphtraj"]; print(s["command"], " ".join(s["args"]))' $H/.mcp.json 2>&1)
    print -r -- ".mcp.json graphtraj: $mc"
    [[ $mc == "$RT/bin/python -m graphtraj.runtimes.claude.host serve --config $HOSTCFG" ]]; ck $? "00 .mcp.json's graphtraj server is production's Claude host serving $HOSTCFG"
    print -r -- "Codex hooks (information; V and I run the product's Codex hooks entry in $VPROJ as 660): $H/.codex/hooks.json $([[ -e $H/.codex/hooks.json ]] && print present || print absent)"
    ok=0; for f in $AGFILES; do [[ -f $f ]] || { ok=1; print -r -- "  missing: $f"; }; done
    ck $ok "00 the 4 Antigravity plugin files at the Harness root (660) are present"
    print -r -- "  $AGHOST/live/channel.json (a live Antigravity host): $([[ -e $AGHOST/live/channel.json ]] && print present || print absent) | ${SKILLS#$H/}: $([[ -d $SKILLS ]] && print "a directory ($(find $SKILLS -type f | wc -l | tr -d ' ') files; never touched)" || print absent)"
    say "backups under $H/tmp (information; never written; I and done require them unchanged)"
    oldbk_report 00 | tee $SCR/oldbk-00.txt
    [[ ! -e $BK ]]; ck $? "00 backup $BK absent"
    cdef=$(cdef_of $STATE/tasks/$TASKDIR); [[ -n $cdef && -f $cdef ]]; ck $? "00 Task $TASK_ID ready (current_definition ${cdef:t} exists)"
    say "Claude: version and one claude -p probe ($LOGIN_NOTE)"
    C=$(claude_bin); [[ -s $SCR/cc.version ]] || clean $C --version 2>&1 | head -1 > $SCR/cc.version; cv
    P=$(mktemp -d ${TMPDIR:-/tmp}/probe-662.XXXXXX)
    (cd $P && print -r -- "Reply with one line: READY-662 and your model id." | clean /usr/bin/perl -e 'alarm shift; exec @ARGV' 120 $C -p --model $MODEL --output-format stream-json --verbose > $SCR/00-probe.jsonl 2>&1)
    ans=$(clean $CONDA -I -c 'import json, sys
init, result = {}, ""
for line in open(sys.argv[1], errors="replace"):
    try: r = json.loads(line)
    except ValueError: continue
    if r.get("type") == "system" and r.get("subtype") == "init": init = r
    if r.get("type") == "result": result = str(r.get("result", ""))
print("model %s | apiKeySource %s | answer %r" % (init.get("model"), init.get("apiKeySource"), result[:120]))' $SCR/00-probe.jsonl 2>&1)
    print -r -- "claude -p probe: $ans (stream: $SCR/00-probe.jsonl)"
    [[ $ans == *"model $MODEL"* && $ans == *"apiKeySource none"* && $ans == *READY-662* ]]
    ck $? "00 claude -p answers READY-662 on $MODEL through the Claude login (apiKeySource none: no API key)"
    say "Main's Session (I, M, Mr need it) and its PAUSED completion check (read only)"
    id=$(detect_main); [[ -n $id ]] && print -r -- $id > $SCR/main.session; MAIN=$id
    print -r -- "MAIN=${id:-NOT FOUND} (saved to $SCR/main.session)"; [[ -n $id ]]; ck $? "00 Main's Session id found"
    b=$(binding_dir); pn=$(pause_now); print -r -- "binding $b/session.yml: $pn"
    print -r -- $pn > $SCR/pause-00.txt
    [[ $pn == *'user_pause={"paused": true, "revision": '*'}'* && $pn == *'summary_issue='* ]]; ck $? "00 the Main's completion check is PAUSED (user_pause.paused true); snapshot $SCR/pause-00.txt" "$pn"
    print -l $b/checks/*(N/:t) | grep . > $SCR/checks-00.txt
    print -r -- "checker directories now: $(grep -c . $SCR/checks-00.txt) (names in $SCR/checks-00.txt) | Stop events recorded: $(grep -c . $b/stop-events.jsonl 2>/dev/null || print 0)"
    print -r -- "what the Stop hook does while paused (from the code): $PAUSED_TEXT"
    members_idle 00 | head -14 || print "(information at 00: members may run now; Mpre and I wait for them)"
  } 2>&1 | tee $R/00.txt
  grep -q ': FAIL' $R/00.txt && { print "\n00 STOP: a CHECK failed (see above). Nothing was changed. Hand $R/00.txt to the Team."; exit 1; }
  summary 00 "$(grep -E '^(CHECK|TARGET|production|claude|MAIN=|binding|members_idle)' $R/00.txt)"
  print "Success: every 'CHECK 662 00 ...: PASS'."
  next "zsh $THIS B" ;;

B) print "[B] Main. Builds the graphtraj wheel with $CONDA (--no-index --no-deps --no-build-isolation) from git archive TARGET ${TARGET[1,8]} -> $NT; graftling is NOT built: 660's wheels-$GVERSION stays. No network, no login. Dialog: none."
  { product_guard || { print "STOP: product guard (above)"; exit 1; }
    rm -rf $TSRC $WHL $SCR/twheelview; mkdir -p $TSRC $WHL/t $SCR/twheelview || exit 1
    sv=$(clean $CONDA -I -c 'import setuptools, pip; print("setuptools", setuptools.__version__, "| pip", pip.__version__)' 2>&1); ck $? "B setuptools importable offline in $CONDA" "$sv"
    say "graphtraj: git archive $TARGET -> $TSRC"
    gg -C $WT archive $TARGET | tar -x -C $TSRC || exit 1
    (cd $SCR && clean $CONDA -m pip wheel -q --disable-pip-version-check --no-cache-dir --no-index --no-deps --no-build-isolation -w $WHL/t $TSRC) || { print "STOP: the graphtraj wheel build failed"; exit 1; }
    twhl=($WHL/t/graphtraj-$GTVERSION-*.whl(N)); all=($WHL/t/*.whl(N)); print -r -- "graphtraj wheel: ${all[*]:t}"
    (( $#twhl == 1 && $#all == 1 )) || { print "STOP: expected exactly one graphtraj-$GTVERSION wheel"; exit 1; }
    twhl=$twhl[1]; old=($WT0G/graphtraj-$GTVERSION-*.whl(N)); (cd $SCR/twheelview && unzip -qo $twhl) || exit 1
    clean $CONDA -I $S593/pkgdiff532.py graphtraj $twhl archive:$TSRC/src "662 B graphtraj wheel equals git archive ${TARGET[1,8]}" -
    ck $? "B the graphtraj wheel's graphtraj/ files equal git archive ${TARGET[1,8]}"
    dsk=$(unzip -Z1 $twhl | grep -cE '(^|/)desktop/|\.tsx$|\.css$'); print -r -- "graphtraj wheel entries from desktop/ (.tsx, .css): $dsk"
    [[ $dsk == 0 ]]; ck $? "B the graphtraj wheel ships nothing from desktop/src"
    wl=(${(f)"$(unzip -Z1 $twhl)"})   # read whole: grep -q under pipe_fail would fail unzip's write
    (( ${wl[(Ie)graphtraj/runtimes/antigravity/host.py]} && ${wl[(Ie)graphtraj/runtimes/claude/stop_hook.py]} ))
    ck $? "B the graphtraj wheel has 658's Antigravity Main host and 655's Claude Stop hook"
    marker661 "B graphtraj wheel" $SCR/twheelview/graphtraj
    clean $CONDA -I -c 'import sys, tomllib, zipfile
from pathlib import Path
whl, src, old, rng = sys.argv[1], Path(sys.argv[2]), sys.argv[3], sys.argv[4]
spec = tomllib.load(open(src / "pyproject.toml", "rb"))["tool"]["setuptools"]["data-files"]
want = {f"{d}/{Path(f).name}": src / f for d, fs in spec.items() for f in fs}
z, zo = zipfile.ZipFile(whl), zipfile.ZipFile(old)
def data(zf):
    return {n.split(".data/data/", 1)[1]: n for n in zf.namelist() if ".data/data/" in n}
got, gold = data(z), data(zo)
bad = sorted(set(want) ^ set(got)) + sorted(k for k in set(want) & set(got) if z.read(got[k]) != want[k].read_bytes())
print(f"data files in the pyproject: {len(want)} | in the wheel: {len(got)} | differing or missing: {bad or 0}")
print("data files changed since production (660s wheels-1cfc1a80; information):", sorted(k for k in got if k not in gold or z.read(got[k]) != zo.read(gold[k])), "| removed:", sorted(set(gold) - set(got)))
def meta(zf, name):
    return [n for n in zf.namelist() if n.endswith(".dist-info/" + name)][0]
ep = z.read(meta(z, "entry_points.txt")) == zo.read(meta(zo, "entry_points.txt"))
rq = lambda zf: sorted(l.split(":", 1)[1].strip() for l in zf.read(meta(zf, "METADATA")).decode().splitlines() if l.startswith("Requires-Dist:"))
print("Requires-Dist:", rq(z), "| 660 wheel:", rq(zo))
g = [r for r in rq(z) if r.replace(" ", "").startswith("graftling")]
print(f"CHECK 662 B graphtraj data files equal the archive manuals ({len(want)} files): {"PASS" if not bad and want else "FAIL"}")
print(f"CHECK 662 B graphtraj entry_points.txt identical to 660s wheels-1cfc1a80: {"PASS" if ep else "FAIL"}")
print(f"CHECK 662 B graphtraj Requires-Dist identical to 660s wheels-1cfc1a80: {"PASS" if rq(z) == rq(zo) else "FAIL"}")
print(f"CHECK 662 B graphtraj requires {g} (range graftling>=0.12.0,<0.13): {"PASS" if [x.replace(" ", "") for x in g] == [rng] else "FAIL"}")
' $twhl $TSRC ${old[1]:-$WT0G/missing.whl} $RANGE 2>&1 || ck 1 "B graphtraj data files and metadata read"
    leaked=$(unzip -Z1 $twhl | grep -cE '(^|/)(build|__pycache__)/'); print -r -- "graphtraj wheel build/ or __pycache__/ entries: $leaked"
    [[ $leaked == 0 ]]; ck $? "B no build/ or __pycache__ in the graphtraj wheel"
    say "the graphtraj wheel V and I install: $NT; graftling stays 660's $WG"
    rm -rf $NT && mkdir -p $NT && cp -p $twhl $NT/ || exit 1
    (cd $NT && shasum -a 256 *.whl > SHA256SUMS) && print -r -- $TARGET > $NT/COMMIT || exit 1
    (cd $NT && shasum -a 256 -c SHA256SUMS); ck $? "B $NT holds the wheel with SHA256SUMS and COMMIT ${TARGET[1,8]}"
    gs=$(shasum -a 256 $WG/graftling-$GVERSION-*.whl(N) | cut -d' ' -f1); print -r -- "reused graftling wheel: $(print $WG/graftling-$GVERSION-*.whl(N:t)) sha256 $gs | COMMIT $(<$WG/COMMIT)"
    [[ $gs == $GLSHA && $(<$WG/COMMIT) == "$GTAG $GCOMMIT" ]]; ck $? "B the reused graftling wheel is 660's $GTAG wheel (sha256 ${GLSHA[1,16]}..., from git archive ${GCOMMIT[1,8]}), the one production runs"
    print -r -- "wheel sha256: graphtraj $(cat $NT/SHA256SUMS)"
  } 2>&1 | tee $R/B.txt; rc=${pipestatus[1]}
  (( rc == 0 )) && ! grep -q ': FAIL' $R/B.txt || { print "\nB STOP (see above). Hand $R/B.txt to the Team."; exit 1; }
  summary B "$(grep -E '^(CHECK|wheel|reused|Requires-Dist|data files)' $R/B.txt)"
  print "Success: every 'CHECK 662 B ...: PASS'."
  next "zsh $THIS GR    (reuses 661's full suite on exactly ${TARGET[1,8]}; if it does not pass, the fallback is: zsh $THIS G)" ;;

G) print "[G] FALLBACK only (GR's reuse of 661's suite did not pass). Main STARTS THIS STEP IN THE BACKGROUND ITSELF (Runtime background command). Full GraphTraj suite of this Worktree's HEAD (editable; = TARGET ${TARGET[1,8]} outside scripts/adopt-662/) + 660's $GTAG wheel (production's graftling), 6 shards through scripts/run_test_shards.py with -rA; pytest temp under TMPDIR=${TMPDIR:-/tmp} (outside the Harness; checked). Serial queue: waits while another suite runs. This process waits for the shards, then runs 'GR g' and exits; its LAST lines are the verdict and the next command. ~25-30 min. No login, no network. Dialog: none."
  { check_tmp || exit 1
    product_guard || { print "STOP: product guard (above)"; exit 1; }
    whl=($WG/graftling-$GVERSION-*.whl(N)); (( $#whl == 1 )) && [[ $(shasum -a 256 $whl[1] | cut -d' ' -f1) == $GLSHA ]] || { print "STOP: 660's $GTAG wheel is not in $WG with sha256 $GLSHA"; exit 1; }
    pscheck=$(other_suites) || { print -r -- "STOP: $pscheck (nothing was built or started)"; exit 1; }
    GV=${SCR:A}/gvenv-662 O=$AD/G-$(date +%Y%m%dT%H%M%S) RUNTMP=${${TMPDIR:-/tmp}:A}/adopt-662-G-$(date +%Y%m%dT%H%M%S)
    rm -rf $GV; clean $CONDA -m venv --system-site-packages $GV || exit 1
    sp=$(site); D=($GV/lib/python*/site-packages(N))   # production's click, PyYAML, websockets shadow the base Python's (564)
    cp -Rp $sp/click $sp/click-*.dist-info(N) $sp/yaml $sp/_yaml(N) $sp/[Pp]y[Yy][Aa][Mm][Ll]-*.dist-info(N) $sp/websockets $sp/websockets-*.dist-info(N) $D[1]/ || exit 1
    clean $GV/bin/python -m pip install -q --disable-pip-version-check --no-cache-dir --no-index --no-deps $whl[1] || exit 1
    clean $GV/bin/python -m pip install -q --disable-pip-version-check --no-cache-dir --no-index --no-deps --no-build-isolation -e $WT 2>&1 | grep -vi cache
    mkdir -p $O $RUNTMP
    { print -r -- "pytest temp root: $RUNTMP (TMPDIR=${TMPDIR:-/tmp}, outside the Harness)"
      print -r -- "launch environment: HOME USER PATH TERM TMPDIR LANG only (clean(); no provider credential variable reaches the suite)"
      print -r -- "candidate: $(gg -C $WT rev-parse HEAD) | graftling wheel from git archive $GCOMMIT ($GTAG, ${whl[1]:t})"; print -r -- "python: $GV/bin/python"
      (cd ${TMPDIR:-/tmp} && clean $GV/bin/python -I -c 'import importlib.metadata as m; print("test interpreter dependencies:", " | ".join(f"{n} {m.version(n)}" for n in ("click", "PyYAML", "websockets", "pytest", "graftling", "graphtraj")))')
      (cd ${TMPDIR:-/tmp} && clean $GV/bin/python -I -c 'import os, graftling; print("test interpreter graftling:", graftling.__version__, os.path.dirname(graftling.__file__))'); } > $O/run.txt
    extra=(${(Q)${(z)${ADOPT662_PYTEST_ARGS:-}}})
    (( $#extra )) && print -r -- "REHEARSAL: extra pytest args after -- -rA: $extra" >> $O/run.txt
    : > $O/suite.txt
    cat $O/run.txt; print -r -- "record: $O"
    while true; do   # the serial queue: wait (in this process) while another suite runs
      busy=$(other_suites) || { print -r -- "$(date +%T) STOP: ps failed; G did not start" | tee -a $O/wait.txt; print "exit=ps-failed (G did not start)" >> $O/suite.txt; exit 1; }
      [[ -z $busy ]] && break
      print -r -- "$(date +%T) waiting for another suite: $(print -r -- $busy | awk '{print $1}' | tr '\n' ' ')" | tee -a $O/wait.txt; sleep ${ADOPT662_GWAIT:-60}
    done
    print -r -- "$(date +%T) started (6 shards; this step waits for them)" | tee -a $O/wait.txt
    (cd $WT && clean env TMPDIR=$RUNTMP $GV/bin/python scripts/run_test_shards.py --shards 6 --timeout 1500 --log-dir $O/shards -- -rA $extra > $O/suite.txt 2>&1 < /dev/null)
    print "exit=$?" >> $O/suite.txt; print -r -- "$(date +%T) ended (all shards ended: $(tail -1 $O/suite.txt))" | tee -a $O/wait.txt
  } 2>&1 | tee $R/G.txt; rc=${pipestatus[1]}
  (( rc == 0 )) || { print "\nG STOP (see above). Hand $R/G.txt to the Team."; exit 1; }
  print "\n### G: the suite has ended; 'GR g' judges its record"
  zsh $THIS GR g; exit $? ;;

GR) own=${IDS[1]:-}
  if [[ $own == g ]]; then rec=$(grec); kind="this Task's own G record (fallback)"; else rec=$G661; kind="REUSED: Task 661's full suite on exactly TARGET ${TARGET[1,8]}"; fi
  print "[GR] Main, read only. Judges $kind: candidate, graftling, temp root, launch environment, totals, every FAILED/ERROR id and ABNORMAL shard against Task 516's CURRENT definition ONLY. No login. Dialog: none."
  rm -f $R/GR.ok
  { print -r -- "G record: $rec"
    product_guard; ck $? "GR HEAD differs from TARGET ${TARGET[1,8]} only under scripts/adopt-662/ (so the suite's candidate is the adopted product)"
    [[ -f $rec/run.txt && -f $rec/suite.txt ]] || { print "STOP: no G record $rec"; exit 1; }
    grep -q '^exit=' $rec/suite.txt || { print -r -- "G has not finished ($rec/suite.txt has no exit= line). Rerun GR later."; exit 1; }
    sed 's/^/  run.txt: /' $rec/run.txt
    cand=$(sed -n 's/^candidate: \([0-9a-f]\{40\}\).*/\1/p' $rec/run.txt | head -1) gl=$(grep -oE 'git archive [0-9a-f]{40}' $rec/run.txt | head -1 | awk '{print $3}')
    if [[ $own == g ]]; then cdiff=$(gg -C $WT diff --name-only ${cand:-missing} $TARGET 2>&1 | outside_allowed)
      [[ -n $cand && -z $cdiff ]] && gg -C $WT merge-base --is-ancestor $TARGET $cand; ck $? "GR the record's candidate ${cand[1,8]} is TARGET ${TARGET[1,8]} (only scripts/adopt-662/ differs)" "${cdiff//$'\n'/ }"
    else [[ $cand == $TARGET ]]; ck $? "GR the record's candidate is exactly TARGET $TARGET" "${cand:-none}"; fi
    [[ $gl == $GCOMMIT ]] && grep -q "($GTAG" $rec/run.txt; ck $? "GR the record's graftling wheel is from git archive $GTAG ($GCOMMIT)" "${gl:-none}"
    til=$(grep -m1 -E '^test interpreter( dependencies)?:' $rec/run.txt); print -r -- "test interpreter line: ${til:-NOT RECORDED}"
    [[ $til == *"| graftling $GVERSION |"* ]]; ck $? "GR the test interpreter imported graftling $GVERSION (metadata)"
    tmp=$(sed -n 's/^pytest temp root: \([^ ]*\).*/\1/p' $rec/run.txt | head -1)
    [[ -n $tmp && ${tmp:A}/ != ${H:A}/* ]] && grep -q 'outside the Harness' $rec/run.txt; ck $? "GR pytest temp root is outside the Harness" "${tmp:-none}"
    le=$(sed -n 's/^launch environment: \(.*\) only.*/\1/p' $rec/run.txt | head -1); les=(${(o)=le})
    [[ ${(j: :)les} == "HOME LANG PATH TERM TMPDIR USER" ]]; ck $? "GR clean launch environment recorded (HOME USER PATH TERM TMPDIR LANG only)" "${le:-none}"
    sl=($rec/shards/*.log(N.)); print -r -- "shard logs: ${#sl} | $(grep -m1 '^test run id' $rec/suite.txt)"
    [[ $own == g ]] || { (( ${#sl} == 6 )); ck $? "GR the reused record has its 6 shard logs"; }
    tot=$(grep -E '^=*.* (passed|failed)|^[0-9]+ (failed|errors|passed)' $rec/suite.txt | tail -1); ex=$(sed -n 's/^exit=//p' $rec/suite.txt | tail -1)
    print -r -- "totals: ${tot:-NOT FOUND} | exit: ${ex:-NOT FOUND}"
    sr_classify $rec
    rf=0; grep -q '^REHEARSAL' $rec/run.txt && rf=1   # a rehearsal -k filter leaves shards with nothing collected (exit 5)
    (( SR_NEW == 0 )) && [[ $ex == 0 || ( $ex == 1 && ( $SR_ANY == 1 || $rf == 1 ) ) ]]; ck $? "GR the record has no new failure and no ABNORMAL shard" "$( (( $#SR_IDS )) && print "$#SR_IDS NEW ids")"
  } 2>&1 | tee $R/GR.txt; rc=${pipestatus[1]}
  verdict=PASS; (( rc == 0 )) && ! grep -q ': FAIL' $R/GR.txt || verdict=FAIL
  summary GR "$(grep -E '^(G record|totals|CHECK|  NEW|  known|  ABNORMAL|test interpreter|STOP)' $R/GR.txt)"
  kn=$(grep -c '^  known ' $R/GR.txt) nw=$(grep -c '^  NEW: ' $R/GR.txt) ab=$(grep -c '^  ABNORMAL shard' $R/GR.txt)
  print -r -- "RESULT 662 G/GR: $verdict | ${kind} | ${$(sed -n 's/^totals: //p' $R/GR.txt | tail -1):-no totals} | known non-blocking ids: $kn | NEW ids: $nw | ABNORMAL shards: $ab" | tee -a $R/GR.txt
  [[ $verdict == PASS ]] && touch $R/GR.ok
  if [[ $verdict == PASS ]]; then next "zsh $THIS V"
  elif [[ $own == g ]]; then next "none: NEW ids or an ABNORMAL shard in this Task's own G. Hand $R/GR.txt and $(grec)/suite.txt to the Team; no adoption."; exit 1
  else next "zsh $THIS G    (FALLBACK: Main starts it as a BACKGROUND command; the reuse did not pass; hand $R/GR.txt to the Team as well)"; exit 1; fi ;;

V) print "[V] Main. Before the install, outside production: a scratch venv ($VV) with the NEW graphtraj wheel + 660's graftling wheel + production's click, yaml and websockets; then the product's own prediction of EVERY file I writes: a scratch project ($VPP) holding copies of production's hook copy, 3 Claude entries and 4 Antigravity files (production paths mapped to the scratch ones), where the NEW wheel runs the Claude host configuration --write and the Antigravity host configuration --project <scratch> --write; the result, mapped back, is the prediction ($VPRED), compared with production. The real MCP and Codex entries in an isolated project ($VPROJ). Writes nothing in $H outside $SCR and $AD. No login. Dialog: none. ~1 min."
  { rm -f $R/V.ok
    [[ $(<$NT/COMMIT) == $TARGET ]] && (cd $NT && shasum -a 256 -c SHA256SUMS) || { print "STOP: no checked wheel in $NT: run B first"; exit 1; }
    product_guard; ck $? "V product guard"
    gt=($NT/graphtraj-$GTVERSION-*.whl(N)) gw=($WG/graftling-$GVERSION-*.whl(N))
    rm -rf $VV; clean $CONDA -m venv $VV || exit 1
    clean $VV/bin/python -m pip install -q --disable-pip-version-check --no-cache-dir --no-index --no-deps $gt[1] $gw[1] || exit 1
    sp=$(site) D=($VV/lib/python*/site-packages(N))
    cp -Rp $sp/click $sp/click-*.dist-info(N) $sp/yaml $sp/_yaml(N) $sp/[Pp]y[Yy][Aa][Mm][Ll]-*.dist-info(N) $sp/websockets $sp/websockets-*.dist-info(N) $D[1]/ || exit 1
    pc=$(clean $VV/bin/python -m pip check --disable-pip-version-check 2>&1); ck $? "V scratch venv pip check" "${pc[1,120]}"
    clean $VV/bin/python -I $S593/onegraft.py $VV $GVERSION | grep -E '^CHECK|layout:'; ck ${pipestatus[1]} "V one graftling $GVERSION from 660's wheel in the scratch venv (onegraft.py)"
    marker661 "V scratch venv" $D[1]/graphtraj
    say "the scratch project $VPP: production's files, production paths ($RT, $H) mapped to the scratch ones ($VV, $VPP)"
    rm -rf $VPP; mkdir -p $VPP/.claude/skills || exit 1
    cp -Rp $PDIR $VPP/.claude/skills/ || exit 1
    for f in $ENTRIES $AGFILES; do mkdir -p $VPP/${${f#$H/}:h} && cp -p $f $VPP/${f#$H/} || exit 1; done
    inputs=(${(f)"$(cd $VPP && find . -type f | sed 's|^\./||' | sort)"}); print -r -- "inputs (${#inputs}): $inputs"
    v662 subst $RT $VV $H $VPP $VPP/$^inputs || exit 1
    say "the NEW wheel's Claude host configuration --write and Antigravity host configuration --write in $VPP"
    (cd $VPP && clean $VV/bin/python -m graphtraj.runtimes.claude.host configuration --write --project $VPP --claude $(claude_bin)) > $R/V-claude-configuration.txt 2>&1
    ck $? "V Claude host configuration --write in the scratch project rc 0 ($R/V-claude-configuration.txt)"
    (cd $VPP && clean $VV/bin/python -m graphtraj.runtimes.antigravity.host configuration --project $VPP --write) > $R/V-ag-configuration.txt 2>&1
    ck $? "V Antigravity host configuration --project <scratch> --write rc 0 ($R/V-ag-configuration.txt)"
    outputs=(${(f)"$(cd $VPP && find . -type f | sed 's|^\./||' | sort)"})
    added=(${outputs:|inputs}); print -r -- "files in the scratch project after both writes (${#outputs}); new ones: ${added:-none}"
    rm -rf $VPRED; mkdir -p $VPRED && cp -Rp $VPP/. $VPRED/ || exit 1
    v662 subst $VV $RT $VPP $H $VPRED/$^outputs || exit 1
    left=$(grep -rlF -e $VPP -e $VV $VPRED 2>/dev/null | tr '\n' ' '); [[ -z $left ]]; ck $? "V the prediction names no scratch path (all mapped back to $H and $RT)" "${left:-none}"
    say "THE FILES I WRITES (V's prediction against production now)"
    v662 vcompare $VPRED $H | tee $R/V-files.txt
    nch=$(grep -cvE '^UNCHANGED ' $R/V-files.txt)
    (( $(grep -c . $R/V-files.txt) == 10 )); ck $? "V the prediction covers the 10 files I writes (hook copy 3, .mcp.json, settings.local.json, claude-host/config.json, the 4 Antigravity files)"
    print -r -- "REPORT 662 V: $(grep -c '^UNCHANGED ' $R/V-files.txt) UNCHANGED, $nch CHANGED or NEW (I requires exactly this prediction either way)"
    (( nch == 0 )); ck $? "V configuration --write of ${TARGET[1,8]} leaves every one of the 10 production files UNCHANGED (as expected: no runtime, plugin or settings code changed ${OLDT[1,8]}..${TARGET[1,8]})" "$(grep -vE '^UNCHANGED ' $R/V-files.txt | tr '\n' ';')"
    grep -qF "\"command\": \"$RT/bin/python\"" $VPRED/.mcp.json && grep -qF "$RT/bin/python -m graphtraj.runtimes.claude.stop_hook" $VPRED/.claude/settings.local.json
    ck $? "V the predicted .mcp.json serves production's python and settings.local.json keeps 655's Stop hook"
    grep -qF "\"$RT/bin/python\"" $VPRED/.agents/plugins/graphtraj/mcp_config.json && grep -qF "graphtraj.runtimes.antigravity.host" $VPRED/.agents/plugins/graphtraj/mcp_config.json
    ck $? "V the predicted Antigravity plugin's server is production's python -P -m graphtraj.runtimes.antigravity.host"
    print "dialog expected at claude --continue: none (V predicts the hook copy, .mcp.json and settings.local.json UNCHANGED). If the graphtraj-claude-host plugin/hooks trust dialog appears anyway: trust it and tell Main; any other dialog: Esc and tell Main" > $R/V-dialog.txt
    say "real entries of the scratch venv in the isolated project $VPROJ"
    vproject_init $VV/bin/graphtraj; ck $? "V isolated project $VPROJ (own git, graphtraj setup)"
    mcp_probe V-scratch $VV
    codex_hook_check $VV
    mkdir -p $AD && shasum -a 256 $ENTRIES $AGFILES | tee $AD/entries.sha256
  } 2>&1 | tee $R/V.txt; rc=${pipestatus[1]}
  (( rc == 0 )) && ! grep -q ': FAIL' $R/V.txt || { print "\nV STOP (see above). Nothing in production changed. Hand $R/V.txt to the Team."; exit 1; }
  touch $R/V.ok
  summary V "$(grep -E '^(CHECK|REPORT|UNCHANGED|CHANGED|NEW|files in)' $R/V.txt)"
  print "Success: every 'CHECK 662 V ...: PASS'."
  next "zsh $THIS Mpre" ;;

I0) need_main; print "[I0] Main, before Mpre and a rerun of I. Read only, apart from two MOVES (nothing is deleted): when the backup $BK belongs to an I whose install began and R rolled it back, and production equals that backup, it moves $BK to $SCR/backup-run<N>-<time> and that run's I/R records into $R/run<N>/. Otherwise STOP, changing nothing. Other backups under $H/tmp are not touched. No login. Dialog: none."
  { if [[ ! -e $BK ]]; then print -r -- "no backup $BK: nothing to set aside; I may run (it still STOPs when a backup exists)"; exit 0; fi
    nrun=1; while [[ -e $R/run$nrun || -n $(print -l $SCR/backup-run$nrun-*(N)) ]]; do nrun=$(( nrun + 1 )); done
    print -r -- "the failed run being set aside: run$nrun | backup $BK"
    [[ -e $BK/COMPLETE && -e $BK/INSTALL-STARTED ]]; ck $? "I0 $BK has COMPLETE and INSTALL-STARTED (an I whose install began)"
    nr=$(grep -c '^CHECK 662 R ' $R/R.txt 2>/dev/null) nf=$(grep -c '^CHECK 662 R .*: FAIL' $R/R.txt 2>/dev/null)
    [[ -s $R/R.txt && ${nr:-0} -ge 5 && ${nf:-0} == 0 ]]; ck $? "I0 R's record $R/R.txt exists and every CHECK in it passed" "${nr:-0} CHECK lines, ${nf:-0} FAIL"
    tree compare $BK/venv.manifest $RT > $SCR/I0-venv-compare.txt 2>&1; vrc=$?; tail -2 $SCR/I0-venv-compare.txt
    ck $vrc "I0 production venv equals the backup (adopt_tree.py compare, as R)"
    tree compare $BK/plugin.manifest $PDIR > /dev/null 2>&1; ck $? "I0 hook copy equals the backup"
    shasum -a 256 -c $BK/entries.sha256 > /dev/null 2>&1; ck $? "I0 .mcp.json, settings.local.json and config.json equal the backup"
    ag_restored I0
    direct_urls; [[ $DGT == *"$WT0G/graphtraj-$GTVERSION-"* && $DGL == *"$WG/graftling-$GVERSION-"* ]]; ck $? "I0 graphtraj from 660's wheels-${OLDT[1,8]} and graftling $GVERSION from 660's wheel"
    pc=$(clean $RT/bin/python -B -m pip check --disable-pip-version-check 2>&1); ck $? "I0 production pip check" "${pc[1,120]}"
  } 2>&1 | tee $R/I0.txt; rc=${pipestatus[1]}
  (( rc == 0 )) || exit $rc
  [[ -e $BK ]] || { next "zsh $THIS Mpre"; exit 0; }
  grep -q '^CHECK 662 I0 .*: FAIL' $R/I0.txt && { print "\nI0 STOP (see above). Nothing was moved. Hand $R/I0.txt to the Team."; exit 1; }
  { nrun=1; while [[ -e $R/run$nrun || -n $(print -l $SCR/backup-run$nrun-*(N)) ]]; do nrun=$(( nrun + 1 )); done
    NB=$SCR/backup-run$nrun-$(date +%Y%m%dT%H%M%S)
    mv $BK $NB || { print "STOP: moving $BK failed"; exit 1; }
    print -r -- "MOVED $BK -> $NB"
    mkdir -p $R/run$nrun || exit 1
    files=($R/I.txt(N) $R/I.ok(N) $R/I-*(N) $R/R.txt(N) $R/R-*(N))
    (( $#files )) && mv $files $R/run$nrun/ || exit 1
    print -r -- "MOVED to $R/run$nrun/: ${files:t}"
    print -r -- "I failed after the install began; R restored production; I0 set its backup ($NB) and records aside" > $R/run$nrun/SUPERSEDED
    [[ ! -e $BK && -e $NB/COMPLETE && ! -e $R/I.txt && ! -e $R/R.txt ]]; ck $? "I0 backup and run$nrun records set aside; $BK and the current I/R records are absent"
  } 2>&1 | tee -a $R/I0.txt; rc=${pipestatus[1]}
  (( rc == 0 )) && ! grep -q '^CHECK 662 I0 .*: FAIL' $R/I0.txt || { print "\nI0 STOP (see above). Hand $R/I0.txt to the Team."; exit 1; }
  print "Success: every 'CHECK 662 I0 ...: PASS'. I may run again (Mpre right before it)."
  next "zsh $THIS Mpre" ;;

Mpre) need_main; print "[Mpre] Main, right before the USER exits Main (B, GR and V passed). Adoption only with no member running: 662's Leader and Engineer have ended their turns and no other member runs; nothing but the live Claude Main's own host uses production (a_guard); else STOP (never signals). No login. Dialog: none."
  { passed B; ck $? "Mpre B passed"
    gr_passed; ck $? "Mpre G/GR passed ($(grep '^RESULT 662 G/GR: ' $R/GR.txt 2>/dev/null | tail -1))"
    [[ -e $R/V.ok ]]; ck $? "Mpre V passed"
    members_idle Mpre; ck $? "Mpre no member Worker or swarm batch runs, and nothing but the live Claude Main's own host uses production (a_guard)"
  } 2>&1 | tee $R/Mpre.txt
  grep -q ': FAIL' $R/Mpre.txt && { print "\nMpre STOP (see above). A step not passed: run it first. A member or another process running: wait for it to end (never kill it), then rerun Mpre."; exit 1; }
  print "\nWhy Main exits: Main's subagents/tasks calls run in its host process, which keeps the graphtraj modules it loaded; I replaces them. So Main exits before I and resumes after it."
  print "Main tells the USER: type /exit in this Claude Code Main (no dialog expected), then run I in a normal Terminal (no agy open in $H):"
  next "(USER, normal Terminal, after /exit in Main) cd $H && zsh $THIS I" ;;

I) need_main
  print "[I] USER (Main tells the USER first; the USER /exits Main, then runs this in a normal Terminal). Waits for nothing: STOPs if a member or any process uses $RT (strict guard). Backs up to $BK, installs ONLY the graphtraj wheel into $RT in ONE pip --force-reinstall --no-deps --no-index call (graphtraj ${OLDT[1,8]} -> ${TARGET[1,8]}; graftling $GVERSION untouched), then writes ONLY through the product: the Claude host's configuration --write and GraphTraj's Antigravity host configuration --write at the Harness root; checks every file against V's prediction. No login. Dialog: none (one Enter to confirm). ~3 min."
  [[ -e $BK ]] && { print "STOP: $BK exists; I never overwrites a backup. Tell Main. (After a failed I that R rolled back, Main runs: zsh $THIS I0)"; exit 1; }
  [[ -e $R/V.ok ]] && gr_passed && passed B || { print "STOP: B, V or G/GR has not passed. Nothing changed."; exit 1; }
  product_guard || { print "STOP: product guard. Nothing changed."; exit 1; }
  print "Confirm that you typed /exit in the Claude Code Main. Enter to continue, Ctrl-C to stop."; read -r answer
  { members_idle I || { print "STOP: a member or a process using production still runs (above). Nothing changed; wait for it, then rerun I (never kill it)."; exit 1; }
    date '+I start %F %T'
    oldbk_report I > $SCR/oldbk-I-before.txt; print "other backups before the install (never written):"; cat $SCR/oldbk-I-before.txt
    cmp -s $SCR/oldbk-00.txt <(sed 's/^  I /  00 /' $SCR/oldbk-I-before.txt); ck $? "I other backups under $H/tmp as 00 listed them"
    pause_check I
    say "backup: venv (manifest + cp -Rp), hook copy, entry files (mode 600), the Antigravity files, the tools R needs; COMPLETE marker"
    mkdir -p $BK/tools $BK/entries && chmod 700 $BK || exit 1
    cp -p $THIS $SD/v662.py $S593/adopt_tree.py $S593/pkgdiff532.py $BK/tools/ && print -r -- $H > $BK/tools/HARNESS && print -r -- $WT > $BK/tools/WORKTREE \
      && print -r -- $MAIN > $BK/tools/main.session && cp -p $SCR/main.session $BK/main.session || exit 1
    tree manifest $RT $BK/venv.manifest && cp -Rp $RT $BK/venv && tree compare $BK/venv.manifest $BK/venv || { print "STOP: venv backup failed; production unchanged"; exit 1; }
    tree manifest $PDIR $BK/plugin.manifest && cp -Rp $PDIR $BK/plugin || exit 1
    for f in $ENTRIES; do cp -p $f $BK/entries/${${f#$H/}//\//__} || exit 1; done; chmod 600 $BK/entries/*(D) || exit 1
    shasum -a 256 $ENTRIES > $BK/entries.sha256
    mkdir -p $BK/ag && : > $BK/ag-absent.txt && : > $BK/ag-absent-dirs.txt || exit 1
    for f in $AGFILES; do if [[ -e $f ]]; then mkdir -p $BK/ag/${${f#$H/}:h} && cp -p $f $BK/ag/${f#$H/} || exit 1; else print -r -- ${f#$H/} >> $BK/ag-absent.txt; fi; done
    for d in $H/.agents/plugins $AGDIR $AGHOST; do [[ -e $d ]] || print -r -- ${d#$H/} >> $BK/ag-absent-dirs.txt; done
    print -r -- "Antigravity files absent before I (R removes them): $(tr '\n' ' ' < $BK/ag-absent.txt)| absent directories: $(tr '\n' ' ' < $BK/ag-absent-dirs.txt)| present (copied): $(print -l $BK/ag/**/*(N.) | grep -c .)"
    if [[ -d $SKILLS ]]; then tree manifest $SKILLS $BK/skills.manifest || exit 1; else print -r -- absent > $BK/skills.absent; fi
    touch $BK/COMPLETE; print "backup COMPLETE: $BK (kept until the user releases it)"
    shasum -a 256 -c $AD/entries.sha256 > /dev/null; ck $? "I entry and Antigravity files unchanged since V"
    gl_fp > $SCR/graftling-I-before.txt; cmp -s $SCR/graftling-00.txt $SCR/graftling-I-before.txt; ck $? "I graftling unchanged since 00 (before the install)"
    members_idle I-before-pip || { print "STOP: a process started; backup done, production unchanged. Main runs I0 before a rerun."; exit 1; }
    touch $BK/INSTALL-STARTED; date +%s > $R/I-install-start.epoch
    gt=($NT/graphtraj-$GTVERSION-*.whl(N)); (cd $NT && shasum -a 256 -c SHA256SUMS) || exit 1
    say "ONE pip install --force-reinstall --no-deps --no-index ${gt:t} (graphtraj only)"
    clean $RT/bin/python -m pip install --disable-pip-version-check --no-cache-dir --force-reinstall --no-deps --no-index $gt[1]; ck $? "I one pip install of the graphtraj wheel (${TARGET[1,8]})"
    date +%s > $R/I-install-end.epoch
    sp=$(site)
    direct_urls
    [[ $DGT == *"$NT/graphtraj-$GTVERSION-"*.whl* ]]; ck $? "I graphtraj direct_url is wheels-${TARGET[1,8]}"
    gl_fp | tee $SCR/graftling-I-after.txt; cmp -s $SCR/graftling-00.txt $SCR/graftling-I-after.txt; ck $? "I graftling byte-identical to 00 (RECORD, direct_url = 660's wheels-$GVERSION, package files)"
    clean $CONDA -I $S593/pkgdiff532.py graphtraj $gt[1] $sp "662 I installed graphtraj equals the ${TARGET[1,8]} wheel" - | tail -1; ck ${pipestatus[1]} "I installed graphtraj files equal the wheel"
    [[ -d $TSRC/manuals ]] || { mkdir -p $TSRC && gg -C $WT archive $TARGET | tar -x -C $TSRC; }   # B's archive of TARGET
    manuals_check I $RT/share/graphtraj/manuals
    pc=$(clean $RT/bin/python -m pip check --disable-pip-version-check 2>&1); ck $? "I production pip check" "${pc[1,120]}"
    [[ -x $RT/bin/subagents && -x $RT/bin/subagents-mcp && -x $RT/bin/graphtraj-mcp && $(head -1 $RT/bin/graphtraj-mcp) == "#!$RT/bin/python"* ]]
    ck $? "I production bin subagents, subagents-mcp, graphtraj-mcp (this venv's python)"
    pv=$(prod_versions); print -r -- "production graphtraj graftling: $pv"; [[ $pv == "$GTVERSION $GVERSION" ]]; ck $? "I production reports graphtraj $GTVERSION and graftling $GVERSION"
    marker661 "I production" $sp/graphtraj
    say "the Claude host's configuration --write and the Antigravity host's configuration --project <Harness> --write ONLY through the product (never by hand)"
    (cd $H && clean $RT/bin/python -m graphtraj.runtimes.claude.host configuration --write --project $H --claude $(claude_bin)) > $R/I-configuration.txt 2>&1
    ck $? "I Claude host configuration --write rc 0 ($R/I-configuration.txt)"
    (cd $H && clean $RT/bin/python -m graphtraj.runtimes.antigravity.host configuration --project $H --write) > $R/I-ag-configuration.txt 2>&1
    ck $? "I Antigravity host configuration --write rc 0 ($R/I-ag-configuration.txt)"
    v662 icompare $VPRED $H | tee $R/I-compare.txt; ck ${pipestatus[1]} "I every file both writes produced equals V's prediction (10 files; above)"
    diff -r $BK/plugin $PDIR > /dev/null 2>&1; ck $? "I the hook copy is byte-identical to the backup (V predicted UNCHANGED)"
    if [[ -f $BK/skills.manifest ]]; then tree compare $BK/skills.manifest $SKILLS > /dev/null 2>&1; ck $? "I ${SKILLS#$H/} untouched (manifest before and after)"
    else [[ ! -e $SKILLS ]]; ck $? "I ${SKILLS#$H/} still absent"; fi
    say "real entries of production (run in the isolated $VPROJ)"
    mcp_probe I-production $RT
    codex_hook_check $RT
    guard > /dev/null; ck $? "I no process started on $RT during the install"
    pause_check I
    oldbk_report I > $SCR/oldbk-I-after.txt; print "other backups after the install:"; cat $SCR/oldbk-I-after.txt
    cmp -s $SCR/oldbk-I-before.txt $SCR/oldbk-I-after.txt; ck $? "I other backups under $H/tmp untouched: same presence, COMPLETE, mtime and entry count before and after"
  } 2>&1 | tee -a $R/I.txt; rc=${pipestatus[1]}
  if (( rc != 0 )) || grep -q '^CHECK 662 I .*: FAIL' $R/I.txt; then
    [[ -e $BK/INSTALL-STARTED ]] && print "\nI FAILED after the install began. Do not resume Main. Run the rollback now:\n  zsh $BK/tools/steps.zsh R" || print "\nI STOP before the install (production unchanged). Tell Main."
    exit 1
  fi
  touch $R/I.ok
  summary I "$(grep -E '^(I start|backup COMPLETE|graphtraj direct_url|graftling dist-info|CHECK|INFO)' $R/I.txt)"
  print "Success: every 'CHECK 662 I ...: PASS'. Rollback, if ever needed (Main asks the USER first): zsh $BK/tools/steps.zsh R"
  print "\nNext (USER, normal Terminal): resume Main (same Session). Expected dialog: NONE (V predicted every Claude file UNCHANGED). If the graphtraj-claude-host plugin/hooks trust dialog appears: trust it, and tell Main. Any OTHER dialog: Esc, and tell Main its title. If --continue opens another conversation: /exit, then cd $H && claude --resume $MAIN"
  next "(USER) cd $H && claude --continue" ;;

M) need_main; cv; cat <<EOF2 | tee $R/M-prompts.txt
[M] Main (resumed with claude --continue, Session $MAIN). Main does each item itself and saves each raw answer as $R/M-<letter>.txt. Login: none beyond the running Main. Dialog: none expected (a tool permission dialog: 'Yes' once, not always, and tell the Team).
Every tool call below passes its arguments INLINE in the "arguments" field; never use arguments_file. Claude Code may first load a tool's schema with ToolSearch (select:mcp__graphtraj__subagents or select:mcp__graphtraj__tasks); that is allowed (614) and Mr lists it.

[a] Using no tools: list exactly every tool in your current tool list whose name starts with mcp__graphtraj__, mcp__graftling__ or mcp__agents__.
  Success: only mcp__graphtraj__subagents and mcp__graphtraj__tasks.

[b] Using only mcp__graphtraj__subagents: execute status with arguments {} given inline (no agent, no arguments_file). Print whether it was an error. Then using only mcp__graphtraj__tasks: execute task_graph with DEFAULT arguments, exactly {} given inline (no view, no details, no arguments_file). Print only: whether an error was returned, whether the result was shown inline or saved to a file, its view, and how many Tasks it lists. Do NOT open any file a result is saved to.
  Success: both without error; task_graph shown inline, view current, a few Tasks (661's Main view: open Tasks incl. $TASK_ID, their inputs, coarse finished top-level Tasks, a history count).

[c] Nothing to paste. Your completion check stays PAUSED (the user's request; no step changes it). $PAUSED_TEXT
  After [b], END THIS TURN (the paused Stop hook then runs once). The USER then says "continue": run Mr in the next turn.
EOF2
  next "(after [b], the turn end and the USER's 'continue') zsh $THIS Mr" ;;

Mr) need_main; print "[Mr] Main, after M[b] and one turn end. Read only: Main's own transcript after I's install end must hold mcp__graphtraj__subagents and mcp__graphtraj__tasks calls answered without error (593's rec593.py); the ONE default-argument task_graph call judged by 661's rule (main-chain assistant tool_use timed after the install end; v662.py judge with x661.py): inline, not saved to a file, small, 661's default view of the production state; the paused Stop hook ran with no checker; the pause unchanged. No login. Dialog: none."
  { split=$(cat $R/I-install-end.epoch 2>/dev/null); [[ -n $split ]] || { print "STOP: I has not finished (no I-install-end.epoch)"; exit 1; }
    files=(${(f)"$(main_transcripts $R/I-install-end.epoch)"})
    print -r -- "Main transcripts read: $files"
    clean $CONDA -I $S593/rec593.py calls "Main $MAIN" --after $split --need subagents,tasks --old-info $files
    ck $? "Mr Main called mcp__graphtraj__subagents and mcp__graphtraj__tasks after I without error (rec593.py above)"
    clean $CONDA -I $S616/p616.py calls Mr $split - $files
    v662y judge $X661 $STATE $split $R $files; ck $? "Mr the default task_graph view is 661's, small and shown inline (v662.py judge above)"
    print -r -- "the paused Stop hook since I's install end (expected: it ran, appended stop-events.jsonl, started no checker):"
    v662 stopobs $(binding_dir) $split $MAIN $RUNNER/main-sessions/claude-stop-skips.jsonl $SCR/checks-00.txt
    ck $? "Mr the Stop hook ran under the new install at a Main turn end (stop-events.jsonl) and, paused, started no checker (no new checks/<child>) and skipped none"
    pause_check Mr
  } 2>&1 | tee $R/Mr.txt
  grep -q ': FAIL' $R/Mr.txt && { print "\nMr FAIL (see above): did Main do M[b] with inline default arguments, and end its turn before Mr? Hand $R/Mr.txt to the Team."; exit 1; }
  print "Success: every 'CHECK 662 Mr ...: PASS'."
  next "zsh $THIS N" ;;

N) print "[N] Main. $(cv)"; print -r -- $CHILD > $R/N-child-name; cat <<EOF2 | tee $R/N-prompts.txt
[N] Main. One real dispatch: an advisor member on Task $TASK_ID creates the Claude child $CHILD (model $MODEL) through mcp__graphtraj__subagents WITHOUT tools; the child runs Bash and replies $DONEWORD; the member waits, reads and retires it. Login: $LOGIN_NOTE; Main does not ask again. Dialog: none expected (a tool permission dialog: 'Yes' once and tell the Team). 662's Leader and Engineer have ended their turns. ~3-5 min. Paste in the Claude Main (arguments INLINE, never arguments_file):
Using only mcp__graphtraj__tasks: execute swarm with these arguments given inline in the "arguments" field (no arguments_file) {"tasks":[{"task_id":"$TASK_ID","role":"opus_coding_team.advisor","instruction":"This is a production check. Do NOT call submit_result or submit_report. Pass every tool's arguments inline in the arguments field; never use arguments_file. (a) Using the subagents tool (mcp__graphtraj__subagents), create ONE claude child named $CHILD with configuration opus_coding_team.advisor, WITHOUT a tools argument (do not pass tools or disallowed_tools), and this message: <<This is a scripted probe. Call Bash once with exactly: echo $CHILD-tool && sleep 20 ; then reply with exactly: $DONEWORD>>. Quote the raw create result (agent id, session, execution id). If the child asks you to approve a Bash command, approve exactly that command. (b) Call subagents wait on that agent id with timeout_seconds 300, repeating until the execution has ended; quote the final wait result's last_message. Then call subagents status with arguments {agent: <agent id>} and quote its configuration, model and last_message. (c) Retire the child by its agent id and quote the raw result. End your turn."}]}. Print the raw result and end your turn. Do not wait.
  Main saves the raw swarm result as $R/N.txt (it must hold "agent"), every notice of this member as $R/N-main-notice.txt (one line per notice, exactly as received: '[Graftling notice from <alias> · completed · execution <hex>] <its text>' or '[GraphTraj notice from ...] <its text>', header and text on the SAME line), and the member's final reply as $R/N-reply.txt.
  After the member's completed notice, before retiring the member, Main's Bash: zsh $THIS Nr
EOF2
  next "zsh $THIS Nr" ;;

Nr) print "[Nr] Main. Read only: the child $CHILD's and the member's records, one notice, the member's subagents calls (593's nr_read with $DONEWORD, rec593.py, notices499.py). No login. Dialog: none."
  { nr_read; nrc=$?
    ck $nrc "Nr 593's record checks ran (their CHECK lines above)"
  } 2>&1 | tee $R/Nr.txt
  MEMBER=$(sed -n 's/^MEMBER //p' $R/Nr.txt | tail -1)
  { if [[ -s $R/N-main-notice.txt ]]; then nc=$(clean $CONDA -I $S593/notices499.py $R/N-main-notice.txt "$MEMBER"); [[ $nc == 1 ]]; ck $? "Nr Main got exactly one completed notice of the member" "$nc"
    else print "CHECK 662 Nr Main got exactly one completed notice of the member: PENDING (save it to $R/N-main-notice.txt)"; fi
    SID=$(sed -n 's/^SESSION //p' $R/Nr.txt | tail -1); bare=${SID#*:}
    if [[ -n $MEMBER && -n $bare ]]; then   # the member's records by its Session id (593's rs_session_files): archive header, Claude transcript
      mf=(); for f in $SESS/*/session.jsonl(N); do head -1 $f | grep -qF -- $bare && mf+=$f; done; mf+=(${PROJECTS:h}/*/$bare.jsonl(N))
      print -r -- "member $MEMBER (Session $SID) record files: ${#mf}"
      clean $CONDA -I $S593/rec593.py calls "member $MEMBER" --need subagents $mf; ck $? "Nr member called mcp__graphtraj__subagents without error (rec593.py above)"
    else ck 1 "Nr member alias and Session found" "member ${MEMBER:-none}, session ${SID:-none}"; fi
    grep -qF -- $MODEL $R/N-reply.txt 2>/dev/null; ck $? "Nr the member's reply quotes the child's model $MODEL"
    sa=$([[ -r $R/N.txt ]] && grep -oE '"agent" *: *"[^"]+"' $R/N.txt | head -1 | sed -E 's/.*: *"([^"]+)"/\1/')
    [[ -n $sa ]]; ck $? "Nr swarm result has agent" "${sa:-none}"
    [[ -n $sa ]] && print -r -- "SWARM_AGENT $sa"
  } 2>&1 | tee -a $R/Nr.txt
  grep -qE '^CHECK .*: (FAIL|PENDING|NOT OBSERVED|CHECK BY HAND)' $R/Nr.txt && { print "\nNr not passed (see above). PENDING: save the files and rerun Nr. FAIL: hand $R/Nr.txt to the Team."; exit 1; }
  sa=$(sed -n 's/^SWARM_AGENT //p' $R/Nr.txt | tail -1)
  [[ -n $sa ]] && print "\nRetire the member (Main pastes): Using only mcp__graphtraj__subagents: retire with arguments {\"agent\":\"$sa\"} given inline (no arguments_file) and print the raw result."
  print "Success: every CHECK line PASS (child completed with $DONEWORD, created without tools, one execution, notice delivered; member's subagents calls; one notice; model; swarm agent)."
  next "zsh $THIS done    (after retiring the member)" ;;

R) need_main; print "[R] USER (Main asks the USER first; after agreeing the USER /exits Main and runs this in a normal Terminal). Restores the whole venv (graphtraj ${OLDT[1,8]} from 660's wheels-${OLDT[1,8]} + graftling $GVERSION from 660's wheels-$GVERSION), the hook copy, the entry files and the Antigravity files from $BK; the current ones are kept in $BK/after-install-*. No login. Dialog: none at R (one Enter). Enter to continue, Ctrl-C to stop."; read -r answer
  [[ -e $BK/COMPLETE ]] || { print "STOP: no complete backup in $BK (the install starts only after it): production was not changed by I. Tell Main."; exit 1; }
  { members_idle R || { print "STOP: a member or host runs (above). Nothing restored."; exit 1; }
    KEEP=$BK/after-install-$(date +%Y%m%dT%H%M%S); mkdir -p $KEEP/entries
    mv $RT $KEEP/venv && cp -Rp $BK/venv $RT || exit 1
    tree compare $BK/venv.manifest $RT; ck $? "R venv equals the pre-install bytes"
    [[ -e $PDIR ]] && mv $PDIR $KEEP/plugin; cp -Rp $BK/plugin $PDIR || exit 1
    tree compare $BK/plugin.manifest $PDIR; ck $? "R hook copy restored"
    for f in $ENTRIES; do cmp -s $f $BK/entries/${${f#$H/}//\//__} || { cp -p $f $KEEP/entries/ 2>/dev/null; cp -p $BK/entries/${${f#$H/}//\//__} $f; }; done
    shasum -a 256 -c $BK/entries.sha256; ck $? "R entry files restored"
    for f in ${(f)"$(<$BK/ag-absent.txt)"}; do [[ -e $H/$f ]] && { mkdir -p $KEEP/ag/${f:h}; mv $H/$f $KEEP/ag/$f; }; done
    for f in $BK/ag/**/*(N.); do x=${f#$BK/ag/}; cmp -s $f $H/$x || { mkdir -p $KEEP/ag/${x:h} $H/${x:h}; cp -p $H/$x $KEEP/ag/$x 2>/dev/null; cp -p $f $H/$x; }; done
    for d in ${(Oa)${(f)"$(<$BK/ag-absent-dirs.txt)"}}; do [[ -e $H/$d ]] && { mkdir -p $KEEP/agdirs/${d:h}; mv $H/$d $KEEP/agdirs/$d; }; done
    ag_restored R
    direct_urls
    [[ $DGT == *"$T660/adoption/wheels-${OLDT[1,8]}/graphtraj-$GTVERSION-"* && $DGT == *$TOLDSHA* ]]; ck $? "R graphtraj from 660's wheels-${OLDT[1,8]} again (sha256 ${TOLDSHA[1,16]}... in direct_url)"
    [[ $DGL == *"$T660/adoption/wheels-$GVERSION/graftling-$GVERSION-"* && $DGL == *$GLSHA* ]]; ck $? "R graftling $GVERSION from 660's wheel (sha256 ${GLSHA[1,16]}... in direct_url)"
    pc=$(clean $RT/bin/python -m pip check --disable-pip-version-check 2>&1); ck $? "R pip check" "${pc[1,120]}"
    CH=$H/.graphtraj/claude-host/live/channel.json; [[ -e $CH ]] && mv $CH $KEEP/channel.json && print "moved out a stale $CH"
  } 2>&1 | tee -a $R/R.txt
  grep -q '^CHECK 662 R .*: FAIL' $R/R.txt && { print "\nR left a difference (above). Do not resume Main; hand $R/R.txt to Main. R can be rerun."; exit 1; }
  print "Success: every 'CHECK 662 R ...: PASS'. Then (USER): cd $H && claude --continue (expected: no dialog; any dialog: Esc, tell Main)" ;;

done) need_main; print "[done] Main. Read only: every CHECK line of every step's raw file, production now and the pause. No login. Dialog: none."
  { miss=""
    steps=(00 B GR V Mpre I Mr Nr)
    runs=($R/run<->(N/))
    (( $#runs )) && steps+=(I0)   # a failed I was set aside: I0 must have passed
    for d in $runs; do print -r -- "SUPERSEDED ${d:t}: $(cat $d/SUPERSEDED 2>/dev/null || print 'set aside by I0') | its CHECK FAIL lines (not counted): $(cat $d/*.txt(N) | grep -c '^CHECK .*: FAIL')"; done
    for s in $steps; do [[ -s $R/$s.txt ]] || miss="$miss $s"; done
    grep -h '^CHECK ' $R/${^steps}.txt(N)
    grep -h '^RESULT 662 ' $R/GR.txt(N) $R/Mr.txt(N); grep -h '^REPORT 662 ' $R/V.txt(N)
    np=$(cat $R/${^steps}.txt(N) | grep -c '^CHECK .*: PASS') nf=$(cat $R/${^steps}.txt(N) | grep -cE '^CHECK .*: (FAIL|PENDING|NOT OBSERVED|CHECK BY HAND)')
    say "production now"
    print -r -- "graphtraj graftling: $(prod_versions)"; direct_urls
    [[ $DGT == *"$NT/graphtraj-$GTVERSION-"* && $DGL == *"$WG/graftling-$GVERSION-"* && $DGL == *$GLSHA* ]]
    ck $? "done production graphtraj from wheels-${TARGET[1,8]}, graftling $GVERSION from 660's wheels-$GVERSION"
    gl_fp > $SCR/graftling-done.txt; cmp -s $SCR/graftling-00.txt $SCR/graftling-done.txt; ck $? "done graftling byte-identical to 00"
    pause_check done
    print -r -- "backup kept until the user releases it: $BK ($([[ -e $BK/COMPLETE ]] && print COMPLETE || print 'NOT FOUND'))"
    print -r -- "steps without a raw file:${miss:- none} | CHECK PASS $np | CHECK not passed $nf"
    [[ -z $miss && $nf == 0 ]]; ck $? "done every step ran and every CHECK passed"
  } 2>&1 | tee $R/done.txt
  grep -q '^CHECK 662 done every step ran and every CHECK passed: PASS' $R/done.txt && ! grep -qE '^CHECK .*: FAIL' $R/done.txt || { print "\ndone: FAIL (see above). Hand $R/done.txt to the Team."; exit 1; }
  print "Success: every 'CHECK 662 done ...: PASS' (production graphtraj ${TARGET[1,8]} + graftling $GVERSION unchanged; the pause unchanged)."
  next "Main: hand $R to the Team; Task 662 steps complete. The backup $BK stays until the user releases it. Rollback (Main asks the USER first): zsh $BK/tools/steps.zsh R" ;;

*) print "usage: zsh $THIS 00|B|GR [g]|G|V|I0|Mpre|I|M|Mr|N|Nr|done|R"; exit 2 ;;
esac
