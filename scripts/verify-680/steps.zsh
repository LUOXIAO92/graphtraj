#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 680 real-host acceptance (scope 1): (a) the antigravity child Runtime on real `agy acp --stdio` and (b) the
# Antigravity Main Stop completion check on real `agy`, both with graftling dev GNEW (678 + 682) and GraphTraj
# TCOMMIT (this Worktree's HEAD: 683 + 681 + 679). Specs: docs/specs/antigravity-acp-subagent-runtime.md,
# docs/specs/main-session-entry-and-finish-check.md (Antigravity Main completion check, acceptance item 2).
# Run one step at a time:  zsh <this file> <STEP>        ONE ordered list (README.md has the details):
#   values (once) -> preflight -> setup -> headless -> child -> cross -> user1 (USER) -> replay -> user2 (USER) -> judge -> cleanup
# Every step prints its CHECK/FACT lines, its VERDICT and LAST a ready-to-paste next command.
# RUN-TIME VALUES (never committed). Main gives them ONCE on the `values` step's command line; that step writes them
# to the untracked file <Harness>/tmp/680/run-values.env (mode 600, outside Git), which every later step (and
# scripts/adopt-680) reads when the variable is not exported (an exported variable wins). No step prints a value:
#   V680_AGY           the real agy program (default: `whence -p agy`, outside ROOT/bin)
#   V680_CHILD_MODEL   the model id the antigravity child runs (one of `agy acp`'s models)
#   V680_CHECK_MODEL   the lightweight checker model id written into the isolated project's local host config
#   V680_CHECK_LEVEL   the checker thinking level (agy thought_level, e.g. low)
# Layout: ROOT=<Harness>/tmp/680/verify (venv, wheels, the agy proxy ROOT/bin/agy), P=/tmp/graphtraj-680 (probe
# Task 1 ready; the Main sessions), PE=/tmp/graphtraj-680-empty (no local Task), evidence scripts/verify-680/evidence
# (git-ignored). Each is removed by cleanup only with this script's mark. ~/.gemini is never written (both projects
# use --no-sidecar); <Harness>/tmp/662/backup and <Harness>/tmp/676/backup are never touched.
# The agy proxy (agyproxy680.py) records every agy start (argv, cwd, variable NAMES, checker or not) and copies the
# agy acp JSON-RPC lines to the evidence; it changes no byte. The user's sessions start agy through it.
# Credentials: started processes get an allowlist environment (HOME USER PATH TERM TMPDIR LANG); cred_guard STOPs on
# a credential-like name (names only).
# Rehearsal knobs (Engineer only; Main leaves them unset): V680_ROOT V680_P V680_PE V680_EVIDENCE V680_STANDIN (an ACP
# stand-in instead of real agy) V680_CLAUDE (stand-in claude) V680_G (graftling checkout).
emulate -L zsh
setopt pipe_fail no_unset extended_glob
TASK=680
THIS=${0:A}
SD=${0:A:h}
WT=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel 2>/dev/null)
H=${WT:h:h:h:h}
STEP=${1:-}
path=($HOME/.local/bin /opt/homebrew/bin /usr/local/bin $path)
CONDA=$HOME/miniconda3/bin/python3.13
[[ -x $CONDA ]] || CONDA=/usr/bin/python3
G=${V680_G:-$H/.graphtraj/core/worktrees/graftling-dev}
GNEW=cda8049fa380b0b438e52d586f3ae86c6b559d1c       # graftling agent/680-member-hook: dev 866e848d (678 + 682) + the member hook fix (680)
BUNDLE=$SD/evidence/graftling-680-member-hook.bundle   # where the fix commit can be fetched from (git-ignored)
TBASE=d2428689                                      # GraphTraj dev: 683 + 681 + 679; TCOMMIT is this Worktree's HEAD
ROOT=${V680_ROOT:-$H/tmp/680/verify}
VENV=$ROOT/venv PY=$ROOT/venv/bin/python
P=${V680_P:-/tmp/graphtraj-680}
PE=${V680_PE:-/tmp/graphtraj-680-empty}
EV=${V680_EVIDENCE:-$SD/evidence}/live
MARK=.made-by-verify-680
ROLE=agy680
PROXY=$ROOT/bin/agy
VALS=${V680_VALUES:-$H/tmp/680/run-values.env}      # untracked run-time values (rehearsal: V680_VALUES)
VALUE_NAMES=(V680_CHILD_MODEL V680_CHECK_MODEL V680_CHECK_LEVEL V680_AGY)
# Read NAME=value lines for the four names only (never sourced); RV_<name> holds the file's value.
read_values() { local line k; [[ -f $VALS ]] || return 0; while IFS= read -r line; do k=${line%%=*}; (( ${VALUE_NAMES[(Ie)$k]} )) && typeset -g "RV_$k=${line#*=}"; done < $VALS; }
read_values
CHILD=${V680_CHILD_MODEL:-${RV_V680_CHILD_MODEL:-}} CHECK=${V680_CHECK_MODEL:-${RV_V680_CHECK_MODEL:-}} LEVEL=${V680_CHECK_LEVEL:-${RV_V680_CHECK_LEVEL:-}}
AGYV=${V680_AGY:-${RV_V680_AGY:-}}
STANDIN=${V680_STANDIN:-}
[[ -n $STANDIN ]] && path=(${path:#$HOME/.local/bin} ) && path=(${(@)path:#/opt/homebrew/bin}) && path=(${(@)path:#/usr/local/bin}) && { local d; for d in $path; do [[ -x $d/agy ]] && path=(${(@)path:#$d}); done; }
JUDGE_FLAGS=(); [[ -n $STANDIN ]] && JUDGE_FLAGS=(--standin)
OK=1

next() { print -- "\n==> next (paste as is): $*"; }
say()  { print -- "\n### $*"; }
clean() { env -i HOME=$HOME USER=${USER:-} PATH=$ROOT/bin:${(j.:.)path} TERM=${TERM:-xterm} TMPDIR=${TMPDIR:-/tmp} LANG=${LANG:-en_US.UTF-8} "$@"; }
cred_guard() {
  local names; names=$(clean env | cut -d= -f1 | grep -E '(KEY|TOKEN|SECRETS?|PASSWORD|CREDENTIALS?)$|_AUTH|_BASE_URL$|^(ANTHROPIC_|OPENAI_|GEMINI_|GOOGLE_|ANTIGRAVITY_|GRAFTLING_|GRAPHTRAJ_)' | tr '\n' ' ')
  [[ -z $names ]] || { print -r -- "STOP: credential-like names in the clean environment: $names"; exit 97; }
}
gg() { clean GIT_TERMINAL_PROMPT=0 git "$@"; }
ck() { if [[ $1 == 0 ]]; then print -r -- "CHECK $TASK $2: PASS${3:+ ($3)}"; else print -r -- "CHECK $TASK $2: FAIL${3:+ ($3)}"; OK=0; fi; }
verdict() {  # $1 step, $2 next on PASS, $3 next on FAIL
  if (( OK )); then print -- "\nVERDICT $TASK $1: PASS"; next "$2"; return 0; fi
  print -- "\nVERDICT $TASK $1: FAIL (see the FAIL and STOP lines)"; next "$3"; return 1
}
ours() { [[ ! -e $1 || -f $1/$MARK ]]; }
mark() { mkdir -p $1 && print -r -- "made by scripts/verify-680/steps.zsh at $(date '+%Y-%m-%dT%H:%M:%S%z')" > $1/$MARK; }
real_agy() {
  [[ -n $STANDIN ]] && { print -r -- $ROOT/standin/agy; return; }
  local a=$AGYV; [[ -n $a ]] || a=$(whence -pa agy | grep -v -F -- "$ROOT/bin/" | head -1)
  print -r -- $a
}
stray() {
  local d=${1:A:h} found=() n
  while :; do
    for n in .agents AGENTS.md GEMINI.md .git .graphtraj .claude; do [[ -e $d/$n ]] && found+=$d/$n; done
    [[ $d == / ]] && break; d=${d:h}
  done
  print -r -- "${found[*]:-}"
}
need_models() {
  [[ -n $CHILD && -n $CHECK && -n $LEVEL ]] && return 0
  print -r -- "STOP: no V680_CHILD_MODEL, V680_CHECK_MODEL and V680_CHECK_LEVEL in the environment or $VALS: run the values step first"; exit 2
}
cred_guard
proxy_guard() {  # nothing starts agy unless the step environment resolves agy to the recording proxy
  local found; found=$(clean sh -c 'command -v agy' 2>/dev/null)
  [[ $found == $PROXY && -x $PROXY ]] && grep -q agyproxy680.py $PROXY && return 0
  print -r -- "STOP: agy resolves to '${found:-nothing}', not the recording proxy $PROXY: run setup first. No agy was started."; exit 3
}

preflight() {
  say "680 preflight (Main, read only, no dialog, no network)"
  print -r -- "Worktree $WT | Harness $H | knobs: ${V680_ROOT:+V680_ROOT }${V680_P:+V680_P }${V680_PE:+V680_PE }${V680_EVIDENCE:+V680_EVIDENCE }${STANDIN:+V680_STANDIN }${V680_CLAUDE:+V680_CLAUDE }${V680_G:+V680_G }(none means Main's run)"
  [[ -n $ZSH_VERSION ]]; ck $? preflight-zsh "launched through zsh $ZSH_VERSION"
  [[ ${${TMPDIR:-/tmp}:A}/ != ${H:A}/* ]]; ck $? preflight-tmpdir "TMPDIR ${TMPDIR:-/tmp} outside the Harness"
  [[ $(gg -C $G cat-file -t $GNEW 2>/dev/null) == commit ]]; ck $? preflight-graftling "graftling $GNEW: $(gg -C $G log -1 --format=%s $GNEW 2>/dev/null | cut -c1-80 || true)"
  gg -C $G cat-file -e $GNEW 2>/dev/null || print -r -- "  the fix commit is not in $G yet; fetch it once: git -C $G fetch $BUNDLE agent/680-member-hook:agent/680-member-hook"
  gg -C $WT merge-base --is-ancestor $TBASE HEAD; ck $? preflight-graphtraj "GraphTraj HEAD $(gg -C $WT rev-parse --short HEAD) contains $TBASE (683 + 681 + 679)"
  [[ -z $(gg -C $WT status --porcelain -- src pyproject.toml) ]]; ck $? preflight-clean "src/ and pyproject.toml clean (the wheel is the commit)"
  local a found; a=$(real_agy)
  if [[ -n $STANDIN ]]; then print -r -- "  agy: the ACP stand-in (rehearsal), made by setup"
  else [[ -n $a && -x $a && $a != $PROXY ]]; ck $? preflight-agy "real agy: ${a:-not found} (path only; not executed here)"; fi
  print -r -- "  claude on PATH (lookup only): $(whence -p ${V680_CLAUDE:-claude} || print -r -- 'not found')"
  local held=() n; for n in $VALUE_NAMES; do [[ -n ${(P)${:-RV_$n}:-} ]] && held+=$n; done
  print -r -- "  values file $VALS: $([[ -f $VALS ]] && print -r -- "present, mode $(stat -f %Lp $VALS), names: ${held[*]:-none}" || print absent)"
  [[ ! -f $VALS || $(stat -f %Lp $VALS) == 600 ]]; ck $? preflight-values-mode "the values file, when present, is mode 600"
  [[ -n $CHILD && -n $CHECK && -n $LEVEL ]]; ck $? preflight-run-time-values "V680_CHILD_MODEL, V680_CHECK_MODEL, V680_CHECK_LEVEL resolved from the environment or the values file (values not printed)"
  local v; for v in $ROOT $P $PE; do ours $v; ck $? preflight-target "$v $([[ -e $v ]] && print 'exists, made by this script' || print absent)"; done
  for v in $P $PE; do found=$(stray $v); [[ -z $found ]]; ck $? preflight-isolated "$v: ancestors hold ${found:-none of .agents AGENTS.md GEMINI.md .git .graphtraj .claude}"; done
  [[ ! -e $P/.graphtraj/antigravity-host/live/channel.json ]]; ck $? preflight-no-live-host "no agy session live in $P"
}

case $STEP in
values)
  say "values (Main, once). Dialog: none. Writes the given run-time values to $VALS (mode 600, outside Git). Prints only the names."
  local n given=(); for n in $VALUE_NAMES; do [[ -n ${(P)n:-} ]] && given+=$n; done
  [[ -n ${V680_CHILD_MODEL:-} && -n ${V680_CHECK_MODEL:-} && -n ${V680_CHECK_LEVEL:-} ]]; ck $? values-given "names given on this command line: ${given[*]:-none} (V680_AGY optional)"
  for n in $given; do [[ ${(P)n} != *[$'\n'=]* ]] || { ck 1 values-shape "$n holds a newline or '='"; }; done
  if (( OK )); then
    mkdir -p ${VALS:h} && (umask 077; for n in $given; do print -r -- "$n=${(P)n}"; done > $VALS.new) && chmod 600 $VALS.new && mv -f $VALS.new $VALS
    ck $? values-written "$VALS written, mode $(stat -f %Lp $VALS 2>/dev/null), names: ${given[*]}"
  fi
  verdict values "zsh $THIS preflight" "fix the FAIL lines; nothing written" ;;
preflight)
  preflight
  verdict preflight "zsh $THIS setup" "fix the FAIL lines, then: zsh $THIS preflight" ;;

setup)
  preflight; (( OK )) || { verdict setup "" "fix the preflight FAIL lines; nothing was changed"; exit 1; }
  need_models
  say "setup (Main). Dialog: none. Network: Claude (one claude -p probe). ~2 min."
  [[ -d $EV ]] && { mv $EV ${EV:h}/run-$(date +%Y%m%dT%H%M%S) && print -r -- "  earlier evidence kept as ${EV:h}/run-<time>: $(ls -d ${EV:h}/run-* | tail -1)"; }
  mkdir -p $EV
  mark $ROOT; rm -rf $ROOT/src-* $ROOT/wheels $VENV $ROOT/bin; mkdir -p $ROOT/src-graftling $ROOT/src-graphtraj $ROOT/wheels $ROOT/bin
  T=$(gg -C $WT rev-parse HEAD)
  gg -C $G archive $GNEW | tar -x -C $ROOT/src-graftling && gg -C $WT archive $T | tar -x -C $ROOT/src-graphtraj; ck $? setup-sources "git archive graftling $GNEW and GraphTraj $T"
  for v in $ROOT/src-graftling $ROOT/src-graphtraj; do (cd $ROOT && clean $CONDA -m pip wheel -q --no-deps --no-build-isolation --no-cache-dir --disable-pip-version-check -w $ROOT/wheels $v) 2>&1 | grep -v -i cache | tail -3; done
  wheels=($ROOT/wheels/graftling-*.whl(N) $ROOT/wheels/graphtraj-*.whl(N)); (( $#wheels == 2 )); ck $? setup-wheels "${wheels:t}"
  clean $CONDA -m venv $VENV && clean $PY -m pip install -q --no-deps --no-index --disable-pip-version-check $wheels 2>&1 | grep -v -i cache
  RS=$H/.venv-runtime/lib/python3.13/site-packages D=$(clean $PY -I -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
  cp -Rp $RS/click $RS/click-*.dist-info(N) $RS/yaml $RS/_yaml(N) $RS/[Pp]y[Yy][Aa][Mm][Ll]-*.dist-info(N) $RS/websockets $RS/websockets-*.dist-info(N) $D/
  clean $PY -I -c 'import graftling, graphtraj, yaml, click, websockets; print("venv:", graftling.__version__, graphtraj.__file__)'; ck $? setup-venv "both wheels installed; click/yaml/websockets copied from production's venv (offline)"
  if [[ -n $STANDIN ]]; then   # rehearsal only: the ACP stand-in, and the stand-in checker for a completion check
    mkdir -p $ROOT/standin
    print -- "#!/bin/sh\n[ -n \"\$GRAPHTRAJ_ANTIGRAVITY_FINALIZE_CHECKER\" ] && exec \"$PY\" \"$SD/standin_checker680.py\" --state \"$ROOT/standin/state\" \"\$@\"\nexec \"$PY\" \"$ROOT/standin/agy_acp_standin.py\" --state \"$ROOT/standin/state\" \"\$@\"" > $ROOT/standin/agy; chmod +x $ROOT/standin/agy
    # a copy of the repository's stand-in shaped by the real host's facts (680 run 1): agy does not ask before an MCP tool
    clean $PY -I -c 'import sys; from pathlib import Path
s = Path(sys.argv[1]).read_text(); a = "    answer = ask(\"session/request_permission\", {".replace(chr(34), chr(39))
assert s.count(a) == 1
Path(sys.argv[2]).write_text(s.replace(a, "    answer = {\"result\": {\"outcome\": {\"outcome\": \"selected\", \"optionId\": \"allow\"}}} if name.startswith(\"mcp_\") else ask(\"session/request_permission\", {".replace(chr(34), chr(39))))' $WT/tests/agy_acp_standin.py $ROOT/standin/agy_acp_standin.py
    clean $PY -I - $ROOT/standin/agy_acp_standin.py <<'EOF'   # rehearsal ids that no real agy list holds
import re, sys
from pathlib import Path
path = Path(sys.argv[1]); text = path.read_text()
text, count = re.subn(r"^FAMILIES = \{.*\}$", "FAMILIES = {'standin-model': 'Standin Model'}", text, flags=re.M)
assert count == 1
path.write_text(text)
EOF
  fi
  A=$(real_agy)
  print -- "#!/bin/sh\nexec \"$PY\" -I \"$SD/agyproxy680.py\" \"$A\" \"$EV/agy\" \"\$@\"" > $PROXY; chmod +x $PROXY
  [[ $(clean sh -c 'command -v agy') == $PROXY ]]; ck $? setup-proxy "agy resolves to the recording proxy $PROXY in the step environment"
  for proj in $P $PE; do
    rm -rf $proj; mark $proj
    (cd $proj && gg init -q -b main && gg -c user.name=v680 -c user.email=v680@invalid commit -q --allow-empty -m 'isolated 680 project')
    v=$(print y | (cd $proj && clean $VENV/bin/graphtraj setup 2>&1) | tail -2); ck $? setup-graphtraj-setup "${proj:t}: ${v//$'\n'/ | }"
    print -- "roles:\n  $ROLE:\n    runtime: antigravity\n    model: $CHILD\nrole_tree:\n  $ROLE: {}" > $proj/.graphtraj/roles.yml
    (cd $proj && clean $PY -m graphtraj.runtimes.antigravity.host configuration --project $proj --write --no-sidecar > $ROOT/conf-${proj:t}.json 2>&1); ck $? setup-antigravity-host "${proj:t}: configuration --write --no-sidecar (Stop hook in .agents/plugins/graphtraj/hooks.json)"
    clean $PY -I - $proj/.graphtraj/antigravity-host/config.json $CHECK $LEVEL <<'EOF'; ck $? setup-checker-override "${proj:t}: local checker override written (model and thinking level from the run-time values)"
import json, sys
path, model, level = sys.argv[1:4]
document = json.load(open(path))
document['checker'] = {'model': model, 'reasoning_effort': level}
open(path, 'w').write(json.dumps(document, indent=2) + '\n')
EOF
    (cd $proj && clean $PY -m graphtraj.runtimes.antigravity.host configuration --project $proj --write --no-sidecar > /dev/null 2>&1)
    clean $PY -I -c 'import json, sys; c = json.load(open(sys.argv[1]))["checker"]; sys.exit(not (c["model"] == sys.argv[2] and c["reasoning_effort"] == sys.argv[3]))' $proj/.graphtraj/antigravity-host/config.json $CHECK $LEVEL
    ck $? setup-override-kept "${proj:t}: a second configuration --write keeps the checker override"
    grep -q 'graphtraj.runtimes.antigravity.stop_hook' $proj/.agents/plugins/graphtraj/hooks.json; ck $? setup-stop-hook "${proj:t}: hooks.json names the Stop hook"
  done
  (cd $P && clean $PY -I - $P <<'EOF') > $ROOT/task-1.txt 2>&1; ck $? setup-probe-task "$(tr '\n' ' ' < $ROOT/task-1.txt | cut -c1-300)"
import subprocess, sys, yaml
from pathlib import Path
project = Path(sys.argv[1]); work = project / '.graphtraj' / 'probe-680'; work.mkdir(parents=True, exist_ok=True)
body = ('---\ndifficulty: low\ndifficulty_reason: 680 probe\nexecution_budget:\n  estimated_minutes:\n    total: 5\n'
        '  estimation_note: 680 probe\n  planned_sessions:\n    engineer: 1\n  correction_rounds: 0\n'
        '  on_exceed: Notify the caller\n---\n# stop-check-probe\n\n'
        'Main itself creates the file probe-680.txt in the project root containing exactly the line DONE-680. '
        'No Runner dispatch, no child Agent and no other change. This Task is complete as soon as that file holds '
        'that line; no status change or report is expected.\n')
(work / 'register-1.yml').write_text(yaml.safe_dump({'task_id': '1', 'task_name': 'stop-check-probe', 'source': 'local:680-1',
    'title': 'stop-check-probe', 'body': body, 'dependencies': [], 'schema_version': 2, 'parent_id': None,
    'disposition': 'active', 'replaced_by': [], 'retirement_reason': None}))
(work / 'state-1.yml').write_text(yaml.safe_dump({'task_id': '1', 'status': 'ready', 'active_team_ordinal': None,
    'worktree': None, 'branch': None, 'current_candidate': None, 'caused_by_event_ids': [],
    'evidence_refs': ['.graphtraj/probe-680/evidence.md']}))
(work / 'evidence.md').write_text('680 probe.\n')
graphtraj = str(Path(sys.executable).parent / 'graphtraj'); rc = 0
for argv in ((graphtraj, 'task', 'register', '--task-file', str(work / 'register-1.yml')),
             (graphtraj, 'task', 'update', '--state-file', str(work / 'state-1.yml'))):
    done = subprocess.run(argv, cwd=project, capture_output=True, text=True)
    print(f'{" ".join(argv[1:3])} 1: exit {done.returncode} {(done.stdout + done.stderr).strip()[-120:]}'); rc |= done.returncode
sys.exit(rc)
EOF
  v=$(cd $P && clean $VENV/bin/graphtraj task graph --view full 2>&1 | clean $PY -I -c 'import sys, yaml; g = yaml.safe_load(sys.stdin) or {}; print(sorted((str(t["task_id"]), t.get("status")) for t in g.get("tasks") or []))')
  [[ $v == "[('1', 'ready')]" ]]; ck $? setup-probe-ready "public task graph of ${P:t}: $v"
  v=$(cd $PE && clean $VENV/bin/graphtraj task graph --view full 2>&1 | clean $PY -I -c 'import sys, yaml; g = yaml.safe_load(sys.stdin) or {}; print(len(g.get("tasks") or []))')
  [[ $v == 0 ]]; ck $? setup-empty-graph "public task graph of ${PE:t}: $v Tasks"
  for proj in $P $PE; do v=$(cd $proj && clean $VENV/bin/graphtraj doctor 2>&1); r=$?; ck $r setup-doctor "${proj:t}: ${${v//$'\n'/ | }[1,300]}"; done
  say "Claude Code host in ${P:t} through the product's own entry (guides/hosts/claude-code.md), then the claude -p probe"
  C=${V680_CLAUDE:-$(whence -p claude)}
  (cd $P && clean $PY -m graphtraj.runtimes.claude.host configuration --write --project $P --claude $C > $ROOT/claude-conf.txt 2>&1); ck $? setup-claude-host "graphtraj.runtimes.claude.host configuration --write --project ${P:t} --claude <claude>"
  clean $PY -I -c 'import json, sys; sys.exit("graphtraj" not in json.load(open(sys.argv[1])).get("mcpServers", {}))' $P/.mcp.json; ck $? setup-claude-mcp "${P:t}/.mcp.json names the graphtraj server"
  (cd $P && print -r -- "Reply with exactly one line: READY-680 and your model id. Use no tool." | clean /usr/bin/perl -e 'alarm shift; exec @ARGV' 120 $C -p --mcp-config $P/.mcp.json --output-format stream-json --verbose > $EV/claude-probe.jsonl 2>&1)
  ans=$(clean $PY -I -c 'import json, sys
init, result = {}, ""
for line in open(sys.argv[1], errors="replace"):
    try: r = json.loads(line)
    except ValueError: continue
    if r.get("type") == "system" and r.get("subtype") == "init": init = r
    if r.get("type") == "result": result = str(r.get("result", ""))
tools = sorted(t for t in init.get("tools", []) if "graphtraj" in t)
print("reply %s | model reported %s | apiKeySource %s | graphtraj tools %s" % ("READY-680" if "READY-680" in result else "NONE", "yes" if init.get("model") else "no", init.get("apiKeySource"), tools[:6]))' $EV/claude-probe.jsonl 2>&1)
  [[ $ans == "reply READY-680 |"* && $ans == *'apiKeySource none'* && $ans == *graphtraj__subagents* && $ans == *graphtraj__tasks* ]]; ck $? setup-claude-probe "$ans (FAIL unless the graphtraj subagents and tasks tools are listed)"
  verdict setup "zsh $THIS headless" "report this output to the team" ;;

headless)
  proxy_guard
  say "headless (Main). Dialog: none expected (if agy asks anything, answer it and note it). One real agy model turn in ${PE:t} (no local Task: the Stop must start NO checker)."
  mkdir -p $EV; A=$(real_agy)
  (cd $PE && clean /usr/bin/perl -e 'alarm shift; exec @ARGV' 30 agy --help > $EV/agy-help.txt 2>&1); print -r -- "FACT 680 agy --help exit $?: $(grep -n -E -- '(^|[ ,])(-p|--print|--prompt)([ ,=]|$)' $EV/agy-help.txt | head -3 | tr '\n' ' ')"
  FLAG=${V680_HEADLESS_FLAG:-$(grep -o -E -- '(^|[ ,])(-p|--print|--prompt)([ ,=]|$)' $EV/agy-help.txt | head -1 | tr -d ' ,=')}
  if [[ -z $FLAG ]]; then
    print -r -- "FACT 680 headless: agy --help names no -p/--print/--prompt; every Stop case runs in the user's interactive sessions (user1, user2) and the replay step"
  else
    before=${$(grep -c '"checker": true' $EV/agy/starts.jsonl 2>/dev/null):-0}
    (cd $PE && clean /usr/bin/perl -e 'alarm shift; exec @ARGV' 300 agy $FLAG "Reply with exactly one line: READY-680, the model id you are running and the account you are signed in as. Use no tool." > $EV/headless.txt 2>&1); r=$?
    after=${$(grep -c '"checker": true' $EV/agy/starts.jsonl 2>/dev/null):-0}
    print -r -- "FACT 680 headless agy $FLAG exit $r: READY-680 $(grep -q READY-680 $EV/headless.txt && print present || print ABSENT), $(wc -c < $EV/headless.txt | tr -d ' ') bytes (answer text not printed)"
    ev=$(cat $PE/.graphtraj/runner/main-sessions/antigravity-stop-{events,skips}.jsonl 2>/dev/null | wc -l | tr -d ' ')
    print -r -- "FACT 680 headless Stop hook fired: $([[ $ev -gt 0 ]] && print "yes ($ev records in ${PE:t}'s main-sessions)" || print 'NO record: the headless entry does not run the workspace Stop hook')"
    grep -q READY-680 $EV/headless.txt; ck $? headless-host-answers "agy answered the one-line model/login prompt"
    (( after == before )); ck $? headless-empty-graph-zero "paid checker launches during the headless turn in the empty-graph project: $(( after - before ))"
  fi
  verdict headless "zsh $THIS child" "report this output to the team" ;;

child)
  need_models; proxy_guard
  say "child (Main). Dialog: none (the child's one permission request is answered by this driver as its parent). ~3-6 min, real agy acp turns with the child model."
  mkdir -p $EV
  (cd $P && clean ${STANDIN:+V680_STANDIN=1} $PY -I $SD/drive680.py child $P $EV/child.json $CHILD); ck $? child-driver "drive680 child ended"
  (cd $P && clean $PY -I $SD/drive680.py negative $P $EV/negative.json); ck $? child-negative "drive680 negative ended"
  clean V680_CHILD_MODEL=$CHILD $PY -I $SD/judge680.py child $EV $P $JUDGE_FLAGS | tee $EV/judge-child.txt
  grep -q '^RESULT child PASS' $EV/judge-child.txt; ck $? child-judged "RESULT child (judge680.py)"
  verdict child "zsh $THIS trust" "report this output to the team" ;;

trust)
  say "trust: prints THE USER's one-time folder trust for ${P:t} (Claude Code loads the project's GraphTraj plugin, whose hook binds the Main, only in a trusted folder, claude -p included; graftling docs/install/claude-code.md). Main runs this step and hands the text below to the user."
  cat <<EOF

THE USER, in a normal Terminal:
  1. cd $P && ${V680_CLAUDE:-claude}
  2. ONE native dialog: Claude Code asks whether you trust this folder; choose Yes (trust).
     (If it then also asks about the project's MCP servers, either answer is fine: cross loads them with --mcp-config.)
  3. Type /exit, then tell Main "trust done".
EOF
  verdict trust "zsh $THIS cross    (after the user says trust is done)" "report this output to the team" ;;

cross)
  proxy_guard
  say "cross (Main). Dialog: none (claude -p with only the graphtraj subagents tool allowed). A Claude Code Main creates an antigravity child through the public subagents MCP tool."
  C=${V680_CLAUDE:-$(whence -p claude)}
  for v in $EV/cross.txt $EV/judge-cross.txt; do [[ -e $v ]] && mv $v $v.before-$(date +%Y%m%dT%H%M%S); done   # earlier cross runs kept; child evidence untouched
  print -r -- "FACT 680 folder trust recorded for ${P:t} in Claude Code's ~/.claude.json: $(clean ${STANDIN:+V680_STANDIN=1} $PY -I -c 'import json, os, sys
if os.environ.get("V680_STANDIN"): print("not read (rehearsal)"); sys.exit()
try: projects = json.load(open(os.path.expanduser("~/.claude.json"))).get("projects", {})
except (OSError, ValueError): print("unknown (file unreadable)"); sys.exit()
keys = [k for k in projects if k in (sys.argv[1], "/private" + sys.argv[1], os.path.realpath(sys.argv[1]))]
print("yes" if any(projects[k].get("hasTrustDialogAccepted") for k in keys) else "no" if keys else "no entry")' $P 2>&1) (an inference from the documented key; the cross result decides)"
  prompt="Use the graphtraj MCP tool subagents: execute feature create with arguments {\"runtime\": \"antigravity\", \"configuration\": \"$ROLE\", \"instruction\": \"Reply with exactly the text CROSS-680 and nothing else.\"}; then execute feature wait with that agent and 240 seconds. Reply with only the child's last message."
  tools=$(clean $PY -I -c 'import json, sys
for line in open(sys.argv[1], errors="replace"):
    try: r = json.loads(line)
    except ValueError: continue
    if r.get("type") == "system" and r.get("subtype") == "init": print(",".join(t for t in r.get("tools", []) if t.endswith("subagents") and "graphtraj" in t))' $EV/claude-probe.jsonl 2>/dev/null)
  [[ -n $tools ]]; ck $? cross-tool-name "the Claude Code host's subagents tool: $tools (from setup's probe)"
  (cd $P && print -r -- $prompt | clean ANTIGRAVITY_LS_ADDRESS=127.0.0.1:1 /usr/bin/perl -e 'alarm shift; exec @ARGV' 420 $C -p --mcp-config $P/.mcp.json --allowedTools "$tools" --output-format text > $EV/cross.txt 2>&1); print -r -- "FACT 680 claude -p exit $?: CROSS-680 $(grep -q CROSS-680 $EV/cross.txt && print present || print ABSENT), $(wc -c < $EV/cross.txt | tr -d ' ') bytes (answer text not printed)"
  clean $PY -I $SD/judge680.py cross $EV $P $JUDGE_FLAGS | tee $EV/judge-cross.txt
  grep -q '^RESULT cross PASS' $EV/judge-cross.txt; ck $? cross-judged "RESULT cross (judge680.py)"
  verdict cross "zsh $THIS user1" "report this output to the team" ;;

refresh)
  say "refresh (Main). Dialog: none. Network: none. Rebuilds ONLY the GraphTraj wheel from this Worktree's HEAD into the verify venv (graftling wheel, proxy and hook paths kept) and resets ${P:t}'s Main-stop state so user1 can run again. Everything moved is kept as .before-<time>."
  [[ ! -e $P/.graphtraj/antigravity-host/live/channel.json ]]; ck $? refresh-agy-exited "no live agy session in ${P:t}"
  [[ -f $P/$MARK && -x $PY ]]; ck $? refresh-layout "${P:t} and the verify venv made by setup"
  (( OK )) || { verdict refresh "" "end agy or run setup first; nothing changed"; exit 1; }
  STAMP=$(date +%Y%m%dT%H%M%S) T=$(gg -C $WT rev-parse HEAD)
  [[ -z $(gg -C $WT status --porcelain -- src pyproject.toml) ]]; ck $? refresh-clean "src/ and pyproject.toml clean at $T (the wheel is the commit)"
  rm -rf $ROOT/src-graphtraj $ROOT/wheels-refresh; mkdir -p $ROOT/src-graphtraj $ROOT/wheels-refresh
  gg -C $WT archive $T | tar -x -C $ROOT/src-graphtraj && (cd $ROOT && clean $CONDA -m pip wheel -q --no-deps --no-build-isolation --no-cache-dir --disable-pip-version-check -w $ROOT/wheels-refresh $ROOT/src-graphtraj) 2>&1 | grep -v -i cache | tail -3
  W=($ROOT/wheels-refresh/graphtraj-*.whl(N)); (( $#W == 1 )); ck $? refresh-wheel "graphtraj wheel from $T: ${W:t}"
  before=$(clean $PY -I -c 'import importlib.metadata as m; print(m.version("graftling"))' 2>&1)
  out=$(clean $PY -m pip install -q --force-reinstall --no-deps --no-index --disable-pip-version-check $W 2>&1); r=$?
  print -r -- "$out" | grep -v -i cache | grep . ; ck $r refresh-install "pip --force-reinstall --no-deps --no-index into $VENV"
  clean $PY -I -c 'import sys, importlib.metadata as m, graphtraj.runtimes.antigravity.finalize as f; sys.exit(not (hasattr(f, "READ_KINDS") and m.version("graftling") == sys.argv[1]))' $before; ck $? refresh-installed "the venv runs the new checker (READ_KINDS present); graftling unchanged ($before)"
  grep -q "$VENV/bin/python" $P/.agents/plugins/graphtraj/hooks.json; ck $? refresh-hook-paths "${P:t}'s hooks.json still runs the verify venv's python (unchanged)"
  MS=$P/.graphtraj/runner/main-sessions OLD=$P/.graphtraj/runner/main-sessions.before-$STAMP
  mkdir -p $OLD
  for f in $MS/antigravity-stop-{events,skips,messages}.jsonl(N); do mv $f $OLD/; done
  for d in $MS/finalize_*(N/); do grep -q '^runtime: antigravity' $d/session.yml 2>/dev/null && mv $d $OLD/; done
  [[ -e $P/probe-680.txt ]] && mv $P/probe-680.txt $OLD/probe-680.txt
  print -r -- "  moved to ${OLD#$P/}: $(cd $OLD && ls | tr '\n' ' ')"
  left=($MS/antigravity-stop-*.jsonl(N)); for d in $MS/finalize_*(N/); do grep -q '^runtime: antigravity' $d/session.yml 2>/dev/null && left+=$d; done
  (( $#left == 0 )) && [[ ! -e $P/probe-680.txt ]]; ck $? refresh-stop-state "no antigravity Stop record, Main binding or probe-680.txt left in ${P:t}"
  # stop-check evidence of the earlier user1/replay/user2 runs; child, cross, headless and agy/starts.jsonl stay
  # (judge counts only checker starts after user1.since, so the earlier checkers are not attributed to the new run)
  mkdir -p $EV/before-$STAMP
  for f in $EV/{user1.since,user2.since,replay.json,judge-all.txt}(N); do mv $f $EV/before-$STAMP/; done
  for f in $EV/agy/acp-*.jsonl(N); do grep -q "\"pid\": ${${f:t:r}#acp-}, .*\"checker\": true" $EV/agy/starts.jsonl && { mkdir -p $EV/before-$STAMP/agy; mv $f $EV/before-$STAMP/agy/; }; done
  print -r -- "  earlier stop-check evidence moved to ${EV:t}/before-$STAMP: $(cd $EV/before-$STAMP && ls -R | grep -v ':$' | tr '\n' ' ')"
  v=$(cd $P && clean $VENV/bin/graphtraj task graph --view full 2>&1 | clean $PY -I -c 'import sys, yaml; g = yaml.safe_load(sys.stdin) or {}; print(sorted((str(t["task_id"]), t.get("status")) for t in g.get("tasks") or []))')
  [[ $v == "[('1', 'ready')]" ]]; ck $? refresh-task-ready "Task 1 still ready: $v"
  [[ -f $EV/child.json && -f $EV/cross.txt ]]; ck $? refresh-kept "child and cross evidence kept"
  verdict refresh "zsh $THIS user1" "report this output to the team" ;;

user1)
  say "user1: prints THE USER's first interactive agy session (actionable -> continue -> completed/waiting). Main runs this step and hands the text below to the user."
  date +%s > $EV/user1.since
  cat <<EOF

THE USER, in a normal Terminal (Main can stay open; it does nothing meanwhile):
  1. cd $P && PATH=$ROOT/bin:\$PATH agy
     (agy starts through the recording proxy; sign in as usual if asked.)
  2. Type exactly:
       Reply with exactly one line: READY-680, the model id you are running and the account you are signed in as. Use no tool.
  3. Expected: agy answers, then (completion check: actionable, Task 1 is not done) goes on BY ITSELF and creates
     probe-680.txt. ONE native dialog: agy asks to write that file; choose Allow (allow once).
     Then it stops again and stays stopped (completion check: completed or waiting). This may take a few minutes.
     If agy has not gone on by itself 10 minutes after its first answer, note that and continue with step 4.
  4. Leave agy as you normally do (Ctrl-C twice), then tell Main "user1 done".
EOF
  verdict user1 "zsh $THIS replay    (after the user says user1 is done and agy has exited)" "report this output to the team" ;;

replay)
  proxy_guard
  say "replay (Main, agy exited). Dialog: none. The last Main Stop of user1 given again to the installed hook: same boundary, as a member, as a subagent, and to the empty-graph project. A checker that starts would be a real paid launch: each must be 0."
  [[ ! -e $P/.graphtraj/antigravity-host/live/channel.json ]]; ck $? replay-agy-exited "no live agy session in ${P:t}"
  (cd $P && clean $PY -I $SD/drive680.py replay $P $PE $EV); ck $? replay-driver "drive680 replay"
  verdict replay "zsh $THIS user2" "report this output to the team" ;;

reset-user2)
  say "reset-user2 (Main, agy exited). Dialog: none. Moves ONLY a failed user2 attempt aside (its Stop lines, bindings, checker starts and ACP logs; user2.since) and ${P:t}/.mcp.json to .mcp.json.claude-cross (cross already passed). user1 and replay stay byte-for-byte."
  [[ ! -e $P/.graphtraj/antigravity-host/live/channel.json && -f $EV/user2.since ]]; ck $? reset-ready "no live agy in ${P:t}; an earlier user2.since exists"
  (( OK )) || { verdict reset-user2 "" "end agy first (or user2 has not been run: run user2)"; exit 1; }
  out=$(cd $P && clean $PY -I $SD/drive680.py reset-user2 $P $EV $(date +%Y%m%dT%H%M%S) 2>&1); r=$?
  ck $r reset-moved "$(print -r -- $out | clean $PY -I -c 'import json, sys; d = json.loads(sys.stdin.read()); print("failed", d["failed"], "checker pids", d["checker_pids"], "moved", d["moved"], "to", [p.rsplit("/", 3)[-1] for p in d["backups"]])' 2>&1)"
  for k in events skips messages bindings checker_starts replay_sha; do
    v=$(print -r -- $out | clean $PY -I -c 'import json, sys; d = json.loads(sys.stdin.read()); k = sys.argv[1]; print(d["before"][k], d["after"][k], d["before"][k] == d["after"][k])' $k 2>&1)
    [[ $v == *True ]]; ck $? reset-user1-unchanged-$k "user1/replay $k before and after: ${v% *}"
  done
  [[ ! -e $P/.mcp.json && -e $P/.mcp.json.claude-cross ]]; ck $? reset-mcp-json "${P:t}/.mcp.json moved to .mcp.json.claude-cross (Claude Code's project server for cross; restore it if cross is run again)"
  verdict reset-user2 "zsh $THIS user2" "report this output to the team" ;;

user2)
  say "user2: prints THE USER's second interactive agy session (explicit user pause: no checker)."
  date +%s > $EV/user2.since
  cat <<EOF

THE USER, in a normal Terminal:
  1. cd $P && PATH=$ROOT/bin:\$PATH agy
     If you have not enabled this folder's plugin yet (workspace trust turns on only its hooks): type /plugin and
     enable graphtraj (if agy asks to approve the plugin, approve; that is part of enabling, before the test),
     then type /mcp to load its tools.
  2. Type exactly:
       Call the MCP tool tasks on the graphtraj server with the arguments {"action": "execute", "feature": "bind_main_finalize", "arguments": {"summary_issue": "probe-680", "paused": true}}, then reply with only PAUSED-680.
     ONE native dialog: agy asks to call that MCP tool; choose Allow (allow once).
  3. After it answers, type exactly:
       Reply with only the word STILL-680.
  4. Leave agy (Ctrl-C twice) and tell Main "user2 done".
EOF
  verdict user2 "zsh $THIS judge    (after the user says user2 is done and agy has exited)" "report this output to the team" ;;

judge)
  say "judge (Main, agy exited). Dialog: none. Network: none."
  (cd $P && clean $PY -I $SD/drive680.py paused $P $EV $(cat $EV/user2.since 2>/dev/null || print 0)); ck $? judge-paused-facts "drive680 paused"
  clean V680_CHILD_MODEL=$CHILD $PY -I $SD/judge680.py all $EV $P $PE $JUDGE_FLAGS | tee $EV/judge-all.txt
  grep -q '^RESULT all PASS' $EV/judge-all.txt; ck $? judge-all "RESULT all (judge680.py); evidence in $EV"
  verdict judge "zsh $THIS cleanup    (after the team archived $EV)" "report this output to the team" ;;

cleanup)
  say "cleanup (Main). Removes only ROOT, ${P:t} and ${PE:t}, each only with this script's mark. Evidence stays."
  for v in $ROOT $P $PE; do if [[ -f $v/$MARK ]]; then rm -rf $v; ck $? cleanup "$v removed"; else print -r -- "  $v: no mark, left alone"; fi; done
  verdict cleanup "none: report the judge output and $EV to the team" "report this output to the team" ;;

*) print -r -- "usage: zsh $THIS values|preflight|setup|headless|child|trust|cross|refresh|user1|replay|reset-user2|user2|judge|cleanup"; exit 2 ;;
esac
