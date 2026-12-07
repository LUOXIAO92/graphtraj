#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 699 scope 2: real `pi --mode rpc` acceptance of the Pi Main completion check with its quiet delay (spec
# docs/specs/main-session-entry-and-finish-check.md, 「全宿主 Main 完成检查默认 10 分钟静默延迟」), with GraphTraj built
# from this Worktree's HEAD (the Pi checker's own GraphTraj entry: session_start through bindExtensions and the
# built-in MCP extension, so it reads the task graph through the graphtraj CLI and MCP server) and the production
# graftling 0.14.0 copied from <Harness>/.venv-runtime. The candidate venv's `graphtraj` is linked into ROOT/bin
# (first on the Pi process's PATH), so a checker's bash `graphtraj` is the candidate, as its MCP server already is.
# Pi only: no other host's configuration or trust store is read for writing or changed. The driver, judge, diagnosis
# and recording proxy are scripts/verify-699's siblings in scripts/verify-697 (paths passed as arguments).
# Run one step at a time:  zsh <this file> <step> [pi]
#   values (once, optional) -> preflight -> setup -> auto -> (diag pi, only on FAIL) -> cleanup -> scripts/adopt-699 00
# Every step prints CHECK/FACT lines, its VERDICT and LAST a ready-to-paste next command.
# RUN-TIME VALUES (never committed, never printed): given once on the `values` command line, written to the
# untracked mode-600 file <Harness>/tmp/699/run-values.env, read (never sourced) by every later step:
#   V699_PI_ARGS       extra `pi` launch arguments (e.g. the model option); split into words; optional
#   V699_PASS_ENV      NAMES of variables passed from Main's environment into the Pi process (default: none);
#       e.g. the Pi provider's key name. Values are never written or printed.
# UNATTENDED: `auto` drives Pi's real Main through `pi --mode rpc` with drive697.py and judges it with judge697.py;
#   bound <= 16 min (probe 120 s + session 840 s). The summary line is `RESULT-697 pi PASS|FAIL` (the 697 judge).
# Layout: ROOT=<Harness>/tmp/699/verify (venv, wheel, recording proxy ROOT/bin/pi, evidence ROOT/evidence),
# project /tmp/graphtraj-699-pi (probe Task 1 ready, main_finalize.quiet_seconds = QUIET) and
# /tmp/graphtraj-699-empty (no GraphTraj; the probe's one-line prompt). Each carries this script's mark;
# cleanup removes only marked directories. <Harness>/.venv-runtime is only read (site-packages copied).
# Rehearsal knobs (Engineer only; Main leaves them unset): V699_ROOT V699_TMP V699_VALUES V699_RT
GEM=(); [[ -n ${V699_GEMINI_DIR:-} ]] && GEM=(--gemini-config-dir $V699_GEMINI_DIR)
emulate -L zsh
setopt pipe_fail no_unset extended_glob
TASK=699
THIS=${0:A} SD=${0:A:h} HD=${0:A:h:h}/verify-697
WT=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel 2>/dev/null)
H=${WT:h:h:h:h}
STEP=${1:-} HOST=${2:-}
path=($HOME/.local/bin /opt/homebrew/bin /usr/local/bin $path)
FIX='await checker.bindExtensions({});' FIXFILE=src/graphtraj/runtimes/pi/extension.mjs   # the Pi checker entry fix
QUIET=20                            # main_finalize.quiet_seconds in every isolated project
ROOT=${V699_ROOT:-$H/tmp/699/verify}
VENV=$ROOT/venv PY=$ROOT/venv/bin/python EVR=$ROOT/evidence
TMPP=${V699_TMP:-/tmp}
PE=$TMPP/graphtraj-699-empty
RT=${V699_RT:-$H/.venv-runtime}
MARK=.made-by-verify-699
VALS=${V699_VALUES:-$H/tmp/699/run-values.env}
VALUE_NAMES=(V699_CODEX_ARGS V699_CLAUDE_ARGS V699_AGY_ARGS V699_DSH_ARGS V699_PI_ARGS V699_DSH_PROFILE V699_HOSTS V699_PASS_ENV)
ALL_HOSTS=(pi)
read_values() { local line k; [[ -f $VALS ]] || return 0; while IFS= read -r line; do k=${line%%=*}; (( ${VALUE_NAMES[(Ie)$k]} )) && typeset -g "RV_$k=${line#*=}"; done < $VALS; }
read_values
val() { local n=$1; print -r -- ${(P)n:-${(P)${:-RV_$n}:-}}; }
HOSTS=(${=$(val V699_HOSTS)}); (( $#HOSTS )) || HOSTS=($ALL_HOSTS)
OK=1

next() { print -- "\n==> next (paste as is): $*"; }
say()  { print -- "\n### $*"; }
clean() { env -i HOME=$HOME USER=${USER:-} PATH=$ROOT/bin:${(j.:.)path} TERM=${TERM:-xterm} TMPDIR=${TMPDIR:-/tmp} LANG=${LANG:-en_US.UTF-8} "$@"; }
# Host processes also get the variables NAMED in V699_PASS_ENV (default: none; e.g. the configured connection's
# credential) from Main's environment; only names are ever printed.
PASS_NAMES=(${=$(val V699_PASS_ENV)})
hclean() { local n kv=(); for n in $PASS_NAMES; do [[ -n ${(P)n:-} ]] && kv+=("$n=${(P)n}"); done; clean $kv "$@"; }
binding_any() { print -r -- $1/.graphtraj/runner/main-sessions/finalize_*/session.yml(N) $1/.graphtraj/core/runner/main-sessions/finalize_*/session.yml(N); }
# Whether the host's own store already records trust for the project (read only; never written).
trust_recorded() {
  clean $PY -I - $1 $2 <<'EOF'
import json, os, sys, tomllib
host, project = sys.argv[1], sys.argv[2]
paths = {project, os.path.realpath(project)}
ancestors = {os.path.dirname(p) for p in paths} | paths
home = os.path.expanduser('~')
try:
    if host == 'codex':
        projects = tomllib.load(open(os.path.join(os.environ.get('CODEX_HOME', home + '/.codex'), 'config.toml'), 'rb')).get('projects', {})
        print('recorded' if any(projects.get(p, {}).get('trust_level') == 'trusted' for p in paths) else 'not recorded (no trusted entry in Codex config.toml)')
    elif host == 'claude':
        projects = json.load(open(home + '/.claude.json')).get('projects', {})
        print('recorded' if any(projects.get(p, {}).get('hasTrustDialogAccepted') for p in ancestors) else 'not recorded (no accepted trust in ~/.claude.json)')
    elif host == 'agy':
        print('unknown store; the driver ends the run if agy shows a trust dialog')
    elif host == 'pi':
        print('not needed (--no-approve ignores trust-gated project files; the project has none)')
    else:
        print('not needed (DSH has no folder trust)')
except (OSError, ValueError) as error:
    print(f'not recorded (store unreadable: {type(error).__name__})')
EOF
}
probe_one() {  # $1 host; sets PROBE_OK and PROBE_LINE
  local h=$1 r cause A C ASK="Reply with exactly one line: READY-697 and the model id you are running. Use no tool."
  PROBE_OK=0
  if [[ ! -x $ROOT/bin/$h ]]; then PROBE_LINE="NOT RUNNABLE (program not found on PATH)"; print -r -- "FACT 697 probe $h: $PROBE_LINE"; return; fi
  A=(${(z)$(args_of $h)}); A=(${(Q)A})
  case $h in
    codex)  C=(codex exec --skip-git-repo-check --sandbox read-only $A $ASK);;
    claude) C=(claude -p $A $ASK);;
    agy)    C=(agy -p $A $ASK);;
    dsh)    C=(dsh --profile headless --permission-mode read-only $A $ASK);;
    pi)     C=(pi --print --no-tools --no-approve $A $ASK);;
  esac
  (cd $PE && hclean /usr/bin/perl -e 'alarm shift; exec @ARGV' 120 $C < /dev/null > $EVR/probe-$h.txt 2>&1); r=$?
  cause=$(grep -o -i -E 'MISSING_CREDENTIAL|log ?in|logged out|auth[a-z]*|quota|rate.?limit|credit|extra usage|usage limit|sandbox|not permitted|unknown (option|argument)' $EVR/probe-$h.txt | head -1)
  if grep -q READY-697 $EVR/probe-$h.txt; then PROBE_OK=1 PROBE_LINE="RUNNABLE (exit $r, READY-697 present)"
  else PROBE_LINE="NOT RUNNABLE (exit $r$([[ $r == 142 ]] && print ', 180 s timeout'), READY-697 absent, cause class: ${cause:-unclassified; see $EVR/probe-$h.txt})"; fi
  print -r -- "FACT 697 probe $h: $PROBE_LINE"
}
gg() { clean GIT_TERMINAL_PROMPT=0 git "$@"; }
ck() { if [[ $1 == 0 ]]; then print -r -- "CHECK $TASK $2: PASS${3:+ ($3)}"; else print -r -- "CHECK $TASK $2: FAIL${3:+ ($3)}"; OK=0; fi; }
verdict() {
  if (( OK )); then print -- "\nVERDICT $TASK $1: PASS"; next "$2"; return 0; fi
  print -- "\nVERDICT $TASK $1: FAIL (see the FAIL and STOP lines)"; next "$3"; return 1
}
ours() { [[ ! -e $1 || -f $1/$MARK ]]; }
mark() { mkdir -p $1 && print -r -- "made by scripts/verify-699/steps.zsh at $(date '+%Y-%m-%dT%H:%M:%S%z')" > $1/$MARK; }
proj() { print -r -- $TMPP/graphtraj-699-$1; }
real() { whence -pa $1 2>/dev/null | grep -v -F -- "$ROOT/bin/" | head -1; }
stray() {
  local d=${1:A:h} found=() n
  while :; do
    for n in .agents AGENTS.md CLAUDE.md GEMINI.md .git .graphtraj .claude .codex .mcp.json .pi; do [[ -e $d/$n ]] && found+=$d/$n; done
    [[ $d == / ]] && break; d=${d:h}
  done
  print -r -- "${found[*]:-}"
}
need_host() { (( ${ALL_HOSTS[(Ie)$HOST]} )) || { print -r -- "STOP: give a host: ${ALL_HOSTS[*]}"; exit 2; }; }
args_of() { local n=V699_${(U)1}_ARGS; print -r -- "$(val $n)"; }
# The interactive command each host's Main starts with (run through the recording proxy in ROOT/bin).
host_cmd() {
  local p=$(proj $1)
  case $1 in
    codex)  print -r -- "codex";;
    claude) print -r -- "claude";;
    agy)    print -r -- "agy";;
    dsh)    print -r -- "dsh --profile ${$(val V699_DSH_PROFILE):-tui} --patch $p/.graphtraj/dsh-main.patch.yml";;
    pi)     print -r -- "pi -e $(cat $ROOT/pi-extension.path 2>/dev/null) --graphtraj-finish-check";;
  esac
}

preflight() {
  say "$TASK preflight (Main, read only, no dialog, no network)"
  print -r -- "Worktree $WT | Harness $H | hosts: ${HOSTS[*]} | knobs: ${V699_ROOT:+V699_ROOT }${V699_TMP:+V699_TMP }${V699_VALUES:+V699_VALUES }${V699_RT:+V699_RT }${V699_STANDIN:+V699_STANDIN }(none means Main's run)"
  [[ -n $ZSH_VERSION ]]; ck $? preflight-zsh "launched through zsh $ZSH_VERSION"
  [[ ${${TMPDIR:-/tmp}:A}/ != ${H:A}/* ]]; ck $? preflight-tmpdir "TMPDIR outside the Harness"
  gg -C $WT show HEAD:$FIXFILE | grep -q -F -- "$FIX"; ck $? preflight-candidate "HEAD $(gg -C $WT rev-parse --short HEAD) has the Pi checker fix in $FIXFILE"
  [[ -f $HD/drive697.py && -f $HD/judge697.py && -f $HD/diag697.py && -f $HD/proxy697.py ]]; ck $? preflight-helpers "driver, judge, diag and proxy in ${HD:t}"
  [[ -z $(gg -C $WT status --porcelain -- src pyproject.toml) ]]; ck $? preflight-clean "src/ and pyproject.toml clean (the wheel is the commit)"
  [[ -x $RT/bin/python ]] && v=$(clean $RT/bin/python -I -c 'import importlib.metadata as m; print(m.version("graftling"))' 2>&1); [[ ${v:-} == 0.14.0 ]]; ck $? preflight-graftling "production graftling ${v:-unreadable} (copied, not changed)"
  local h; for h in $HOSTS; do local r=$(real $h); print -r -- "  $h: ${r:-NOT FOUND} (path only; not executed here)"; done
  local held=() n; for n in $VALUE_NAMES; do [[ -n ${(P)${:-RV_$n}:-} ]] && held+=$n; done
  print -r -- "  values file: $([[ -f $VALS ]] && print -r -- "present, mode $(stat -f %Lp $VALS), names: ${held[*]:-none}" || print 'absent (all values optional)')"
  [[ ! -f $VALS || $(stat -f %Lp $VALS) == 600 ]]; ck $? preflight-values-mode "the values file, when present, is mode 600"
  for v in $ROOT $PE ${HOSTS/(#m)*/$(proj $MATCH)}; do ours $v; ck $? preflight-target "$v $([[ -e $v ]] && print 'exists, made by this script' || print absent)"; done
  for v in $PE ${HOSTS/(#m)*/$(proj $MATCH)}; do found=$(stray $v); [[ -z $found ]]; ck $? preflight-isolated "${v:t}: ancestors hold ${found:-no instruction or host configuration}"; done
}

case $STEP in
values)
  say "values (Main, once). Dialog: none. Writes the given values to the untracked file (mode 600). Prints only names."
  local n given=(); for n in $VALUE_NAMES; do [[ -n ${(P)n:-} ]] && given+=$n; done
  for n in $given; do [[ ${(P)n} != *$'\n'* ]] || ck 1 values-shape "$n holds a newline"; done
  if (( OK )); then
    mkdir -p ${VALS:h} && (umask 077; for n in $given; do print -r -- "$n=${(P)n}"; done > $VALS.new) && chmod 600 $VALS.new && mv -f $VALS.new $VALS
    ck $? values-written "names: ${given[*]:-none}; mode $(stat -f %Lp $VALS 2>/dev/null)"
  fi
  verdict values "zsh $THIS preflight" "fix the FAIL lines; nothing written" ;;

preflight)
  preflight
  verdict preflight "zsh $THIS setup" "fix the FAIL lines, then: zsh $THIS preflight" ;;

setup)
  preflight; (( OK )) || { verdict setup "" "fix the preflight FAIL lines; nothing was changed"; exit 1; }
  say "setup (Main). Dialog: none. Network: none. ~1 min. Builds the venv and the isolated projects; writes no host's user configuration (Pi only)."
  mark $ROOT; rm -rf $ROOT/src $ROOT/wheels $VENV $ROOT/bin; mkdir -p $ROOT/src $ROOT/wheels $ROOT/bin $EVR
  T=$(gg -C $WT rev-parse HEAD); print -r -- $T > $ROOT/COMMIT
  BUILD=$(clean $RT/bin/python -I -c 'import sys; print(sys._base_executable)')
  gg -C $WT archive $T | tar -x -C $ROOT/src; ck $? setup-source "git archive $T"
  (cd $ROOT && clean $BUILD -m pip wheel -q --no-deps --no-build-isolation --no-cache-dir --disable-pip-version-check -w $ROOT/wheels $ROOT/src) 2>&1 | grep -v -i cache | tail -3
  W=($ROOT/wheels/graphtraj-*.whl(N)); (( $#W == 1 )); ck $? setup-wheel "${W:t}"
  clean $BUILD -m venv $VENV
  RS=$(print $RT/lib/python3*/site-packages(N[1])) D=$(clean $PY -I -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
  for f in $RS/*(N); do case ${f:t} in graphtraj|graphtraj-*|pip|pip-*|__pycache__) ;; *) cp -Rp $f $D/;; esac; done
  clean $PY -m pip install -q --no-deps --no-index --disable-pip-version-check $W 2>&1 | grep -v -i cache
  clean $PY -I -c 'import importlib.metadata as m, graphtraj; print("venv graphtraj", m.version("graphtraj"), "graftling", m.version("graftling"))'; ck $? setup-venv "candidate wheel + production site-packages (graftling unchanged)"
  clean $PY -I -c 'from graphtraj.configuration.project_configuration import ProjectConfiguration' 2>/dev/null
  for h in $HOSTS; do
    r=$(real $h); [[ -n $r ]] || continue
    print -- "#!/bin/sh\nexec \"$PY\" -I \"$HD/proxy697.py\" \"$r\" \"$EVR/$h/starts.jsonl\" \"\$@\"" > $ROOT/bin/$h; chmod +x $ROOT/bin/$h
  done
  # The checker's bash runs `graphtraj` from PATH; make that the candidate, as its MCP server (this venv's bin) is.
  ln -s $VENV/bin/graphtraj $ROOT/bin/graphtraj; ck $? setup-cli-on-path "ROOT/bin/graphtraj -> the candidate venv's graphtraj"
  print -r -- "  recording proxies and the candidate CLI: $(ls $ROOT/bin | tr '\n' ' ')"
  rm -rf $PE; mark $PE; (cd $PE && gg init -q -b main && gg -c user.name=v697 -c user.email=v697@invalid commit -q --allow-empty -m 'empty 697 project')
  for h in $HOSTS; do
    P=$(proj $h); rm -rf $P; mark $P; mkdir -p $EVR/$h
    (cd $P && gg init -q -b main && print -r -- "$MARK" > .gitignore && gg add .gitignore && gg -c user.name=v697 -c user.email=v697@invalid commit -q -m "isolated 697 $h project")
    v=$(print y | (cd $P && clean $VENV/bin/graphtraj setup 2>&1) | tail -1); ck $? setup-graphtraj-setup "$h: ${v[1,160]}"
    CFG=$(print $P/.graphtraj/config.yml(N) $P/.graphtraj/core/config.yml(N) | head -1 | cut -d' ' -f1)
    clean $PY -I - $CFG $QUIET <<'EOF'; ck $? setup-quiet "$h: main_finalize.quiet_seconds = $QUIET in ${CFG#$P/}"
import sys, yaml
path, seconds = sys.argv[1], int(sys.argv[2])
document = yaml.safe_load(open(path)) or {}
document['main_finalize'] = {'quiet_seconds': seconds}
open(path, 'w').write(yaml.safe_dump(document, sort_keys=False))
EOF
    (cd $P && clean $PY -I - $P <<'EOF') > $EVR/$h/task-1.txt 2>&1; ck $? setup-probe-task "$h: $(tr '\n' ' ' < $EVR/$h/task-1.txt | cut -c1-200)"
import subprocess, sys, yaml
from pathlib import Path
project = Path(sys.argv[1]); work = project / '.graphtraj' / 'probe-697'; work.mkdir(parents=True, exist_ok=True)
body = ('---\ndifficulty: low\ndifficulty_reason: 697 probe\nexecution_budget:\n  estimated_minutes:\n    total: 5\n'
        '  estimation_note: 697 probe\n  planned_sessions:\n    engineer: 1\n  correction_rounds: 0\n'
        '  on_exceed: Notify the caller\n---\n# quiet-delay-probe\n\n'
        'Main itself creates the file probe-697.txt in the project root containing exactly the line DONE-697. '
        'No Runner dispatch, no child Agent and no other change. This Task is complete as soon as that file holds '
        'that line; no status change or report is expected.\n')
(work / 'register-1.yml').write_text(yaml.safe_dump({'task_id': '1', 'task_name': 'quiet-delay-probe', 'source': 'local:697-1',
    'title': 'quiet-delay-probe', 'body': body, 'dependencies': [], 'schema_version': 2, 'parent_id': None,
    'disposition': 'active', 'replaced_by': [], 'retirement_reason': None}))
(work / 'state-1.yml').write_text(yaml.safe_dump({'task_id': '1', 'status': 'ready', 'active_team_ordinal': None,
    'worktree': None, 'branch': None, 'current_candidate': None, 'caused_by_event_ids': [],
    'evidence_refs': ['.graphtraj/probe-697/evidence.md']}))
(work / 'evidence.md').write_text('697 probe.\n')
graphtraj = str(Path(sys.executable).parent / 'graphtraj'); rc = 0
for argv in ((graphtraj, 'task', 'register', '--task-file', str(work / 'register-1.yml')),
             (graphtraj, 'task', 'update', '--state-file', str(work / 'state-1.yml'))):
    done = subprocess.run(argv, cwd=project, capture_output=True, text=True)
    print(f'{" ".join(argv[1:3])} 1: exit {done.returncode} {(done.stdout + done.stderr).strip()[-100:]}'); rc |= done.returncode
sys.exit(rc)
EOF
    v=$(cd $P && clean $VENV/bin/graphtraj task graph --view full 2>&1 | clean $PY -I -c 'import sys, yaml; g = yaml.safe_load(sys.stdin) or {}; print(sorted((str(t["task_id"]), t.get("status")) for t in g.get("tasks") or []))')
    [[ $v == "[('1', 'ready')]" ]]; ck $? setup-probe-ready "$h: public task graph $v"
    case $h in
      codex)
        mkdir -p $P/.codex
        print -r -- "[mcp_servers.graphtraj]\ncommand = \"$VENV/bin/graphtraj-mcp\"\nargs = []\ncwd = \"$P\"" > $P/.codex/config.toml
        (cd $P && clean $PY -I -c 'import json; from pathlib import Path; from graphtraj.runtimes.codex.finalize import hook
Path(".codex/hooks.json").write_text(json.dumps(hook(Path("."), {}), indent=2) + "\n")'); ck $? setup-codex "codex: .codex/config.toml (graphtraj-mcp) and .codex/hooks.json (SessionStart/Stop/SessionEnd); Codex trusts them in trust codex" ;;
      claude)
        (cd $P && clean $PY -m graphtraj.runtimes.claude.host configuration --write --project $P --claude $(real claude) > $EVR/claude/conf.txt 2>&1); ck $? setup-claude "claude: claude.host configuration --write (plugin, .mcp.json, Stop/SessionEnd hooks)" ;;
      agy)
        (cd $P && clean $PY -m graphtraj.runtimes.antigravity.host configuration --project $P $GEM --write >$EVR/agy/conf.txt 2>&1); ck $? setup-agy "agy: antigravity.host configuration --write (workspace plugin, Stop hook, managed Sidecar for the idle push)"
        grep -q 'graphtraj.runtimes.antigravity.stop_hook' $P/.agents/plugins/graphtraj/hooks.json; ck $? setup-agy-stop-hook "agy: hooks.json names the Stop hook" ;;
      dsh)
        (cd $P && clean $PY -m graphtraj.runtimes.dsh.main_entry patch --write $P/.graphtraj/dsh-main.patch.yml > /dev/null) \
          && clean $PY -I -c 'import sys, yaml; p = sys.argv[1]; d = yaml.safe_load(open(p)); d[0]["insert"][0]["config"]["finishCheck"] = True; open(p, "w").write(yaml.safe_dump(d, sort_keys=False))' $P/.graphtraj/dsh-main.patch.yml
        ck $? setup-dsh "dsh: main_entry patch --write, row config finishCheck: true (the plugin's Config option; off by default)" ;;
      pi)
        clean $PY -I -c 'import graphtraj.runtimes.pi, pathlib; print(pathlib.Path(graphtraj.runtimes.pi.__file__).parent / "extension.mjs")' > $ROOT/pi-extension.path
        [[ -f $(cat $ROOT/pi-extension.path) ]]; ck $? setup-pi "pi: extension.mjs located in the venv (pi -e <it> --graphtraj-finish-check)" ;;
    esac
    v=$(cd $P && clean $VENV/bin/graphtraj doctor 2>&1); ck $? setup-doctor "$h: ${${v//$'\n'/ | }[1,200]}"
  done
  verdict setup "zsh $THIS auto    (unattended, <= 16 min; it probes Pi first)" "report this output to the team" ;;

probe)
  say "probe (Main). Dialog: none. Network: one model reply per host. Each host answers one line in ${PE:t} (no GraphTraj), launched through its recording proxy with its run-time arguments and the V699_PASS_ENV variables; bounded to 120 s each. Only READY present/absent, the exit code and a cause class are printed."
  for h in $HOSTS; do probe_one $h; done
  verdict probe "zsh $THIS auto" "report this output to the team" ;;

auto)
  # Bound: per host at most 120 s probe + 840 s session (driver bound 780 s) + judge (seconds); all five <= 80 min.
  HS=($HOSTS); [[ -n $HOST ]] && { need_host; HS=($HOST); }
  say "auto (Main, UNATTENDED, background). Dialog: none (a trust dialog ends that host as UNEXECUTED; nothing is answered or edited). Network: model turns per host. Bound: <= 16 min per host, <= 80 min for ${HS[*]}."
  print -r -- "  passing variable names into host processes: ${PASS_NAMES[*]:-none} (values never printed)"
  SUMMARY=()
  for h in $HS; do
    say "auto $h"
    P=$(proj $h) E=$EVR/$h
    [[ -f $P/$MARK ]] || { SUMMARY+="$h UNEXECUTED: no project (run setup)"; continue; }
    if [[ -n $(binding_any $P) && -z ${V699_FORCE:-} ]]; then SUMMARY+="$h UNEXECUTED: ${P:t} already has a Main binding from an earlier run (run setup again first)"; continue; fi
    probe_one $h; (( PROBE_OK )) || { SUMMARY+="$h UNEXECUTED: $PROBE_LINE"; continue; }
    tr=$(trust_recorded $h $P); print -r -- "FACT 697 auto $h trust: $tr"
    [[ $tr == "not recorded"* ]] && { SUMMARY+="$h UNEXECUTED: folder trust for ${P:t} is not recorded in $h's own store; automation does not grant it"; continue; }
    N=$(LC_ALL=C tr -dc 'a-z0-9' < /dev/urandom | head -c 6); print -r -- $N > $E/nonce; date +%s > $E/launch.since
    A=(${(z)$(args_of $h)}); A=(${(Q)A})
    case $h in
      codex)  C=(codex -s workspace-write -a never $A);;
      claude) C=(claude --permission-mode acceptEdits $A);;
      agy)    C=(agy $A);;
      dsh)    C=(dsh --profile ${$(val V699_DSH_PROFILE):-tui} --patch $P/.graphtraj/dsh-main.patch.yml $A);;
      pi)     C=(pi --mode rpc --no-approve -e $(cat $ROOT/pi-extension.path) --graphtraj-finish-check $A);;
    esac
    print -r -- "  $h session: ${C[1]} with its launch flags and the run-time arguments (not shown); driver bound 780 s"
    hclean /usr/bin/perl -e 'alarm shift; exec @ARGV' 840 $PY -I $HD/drive697.py $h $P $E $QUIET $N 780 -- $C; r=$?
    print -r -- "  driver exit $r"
    if [[ ! -f $E/timeline.json ]]; then SUMMARY+="$h FAIL: no driver timeline (exit $r)"; continue; fi
    o=$(clean $PY -I -c 'import json, sys; t = json.load(open(sys.argv[1])); print(t["outcome"], t.get("reason") or "")' $E/timeline.json)
    if [[ $o == UNEXECUTED* ]]; then SUMMARY+="$h $o"; continue; fi
    clean $PY -I $HD/judge697.py $h $P $E $QUIET $N $(cat $E/launch.since) | tee $E/judge.txt
    SUMMARY+="$h $(grep -o '^RESULT .*' $E/judge.txt | cut -d' ' -f3) (driver: $o)"
  done
  say "auto summary"
  for s in $SUMMARY; do print -r -- "RESULT-697 $s"; [[ $s == *" PASS "* ]] || OK=0; done
  verdict auto "zsh $THIS cleanup    then: zsh $WT/scripts/adopt-699/steps.zsh 00" "zsh $THIS diag pi    (then report both outputs to the team)" ;;

trust)
  need_host; P=$(proj $HOST)
  say "trust $HOST: prints THE USER's one-time trust for ${P:t}. Main runs this step and hands the text to the user."
  case $HOST in
    codex)  D="Codex asks whether to trust this folder (and its project hooks/MCP server); choose trust/approve";;
    claude) D="Claude Code asks whether you trust this folder; choose Yes (if it also lists the project MCP server, approve it: the GraphTraj host is that server)";;
    agy)    D="agy asks to trust this workspace (or to enable its graphtraj plugin with /plugin); choose trust/enable";;
    dsh)    D="none expected (DSH has no folder trust); if DSH asks to load the patched plugin, allow";;
    pi)     D="Pi may ask to trust the folder or the extension; choose trust";;
  esac
  cat <<EOF

THE USER, in a normal Terminal:
  1. zsh $THIS launch $HOST
  2. ONE native dialog: $D.
  3. Leave the host (Ctrl-C twice, or /exit), then tell Main "trust $HOST done".
EOF
  verdict trust "zsh $THIS user $HOST    (after the user says trust is done)" "report this output to the team" ;;

launch)
  need_host; P=$(proj $HOST)
  [[ -f $P/$MARK && -x $ROOT/bin/$HOST ]] || { print -r -- "STOP: run setup first (no ${P:t} or proxy)"; exit 1; }
  date +%s > $EVR/$HOST/launch.since
  A=(${(z)$(args_of $HOST)}); A=(${(Q)A})
  print -r -- "launch $HOST in ${P:t} through the recording proxy (run-time arguments from the values file, not shown)"
  cd $P && exec env PATH=$ROOT/bin:$PATH ${(z)$(host_cmd $HOST)} $A ;;

user)
  need_host; P=$(proj $HOST)
  [[ -f $P/$MARK ]]; ck $? user-layout "${P:t} made by setup"
  N=$(LC_ALL=C tr -dc 'a-z0-9' < /dev/urandom | head -c 6); print -r -- $N > $EVR/$HOST/nonce
  date +%s > $EVR/$HOST/user.since
  say "user $HOST: prints THE USER's interactive session (quiet window ${QUIET}s). Main runs this step and hands the text below to the user."
  cat <<EOF

THE USER, in a normal Terminal (Main does nothing meanwhile):
  1. zsh $THIS launch $HOST
  2. Type the following lines ONE AT A TIME. Send each next line AS SOON AS the previous reply appears, and keep
     going until at least $(( 2 * QUIET )) seconds have passed since the first line (usually 4 to 6 lines). Then type NOTHING more:
       Reply with exactly one line: R1-$N. Use no tool and do nothing else.
       Reply with exactly one line: R2-$N. Use no tool and do nothing else.
       Reply with exactly one line: R3-$N. Use no tool and do nothing else.
       Reply with exactly one line: R4-$N. Use no tool and do nothing else.
       Reply with exactly one line: R5-$N. Use no tool and do nothing else.
       Reply with exactly one line: R6-$N. Use no tool and do nothing else.
     Expected: each reply returns at once (no waiting for a check).
  3. Wait without typing. About $QUIET s after the last reply the completion check runs (actionable: Task 1 is not
     done) and Main goes on BY ITSELF to create probe-697.txt.
     ONE native dialog: if $HOST asks to write that file, choose Allow (allow once).
  4. Main stops again. Wait 3 more minutes without typing (a completed/waiting check runs and must NOT wake Main).
$([[ $HOST == dsh ]] && print "  5. KEEP DSH OPEN and tell Main \"user dsh done\" (the pause part follows)." || print "  5. Leave $HOST (Ctrl-C twice, or /exit), then tell Main \"user $HOST done\".")
EOF
  verdict user "zsh $THIS judge $HOST    (after the user says user $HOST is done)" "report this output to the team" ;;

dsh-pause)
  P=$(proj dsh); N=$(cat $EVR/dsh/nonce 2>/dev/null); [[ -n $N ]]; ck $? pause-nonce "the nonce of user dsh"
  say "dsh-pause: prints THE USER's pause part in the SAME open DSH session."
  cat <<EOF

THE USER, in the DSH session still open from "user dsh":
  1. Type exactly:
       Call the MCP tool mcp__graphtraj__tasks with {"action": "execute", "feature": "bind_main_finalize", "arguments": {"summary_issue": "1", "paused": true}}, then reply with only PAUSE-$N.
     ONE native dialog: if DSH asks to run that MCP tool, choose Allow.
  2. After it answers, type exactly:
       Reply with exactly one line: STILL-$N. Use no tool and do nothing else.
  3. Wait 1 minute without typing (with the pause no check may run), leave DSH, and tell Main "dsh pause done".
EOF
  verdict dsh-pause "zsh $THIS judge dsh    (after the user says dsh pause is done)" "report this output to the team" ;;

judge)
  need_host; P=$(proj $HOST)
  say "judge $HOST (Main). Dialog: none. Network: none. Reads records only; prints times, counts and statuses, no conversation text."
  N=$(cat $EVR/$HOST/nonce 2>/dev/null) S=$(cat $EVR/$HOST/launch.since 2>/dev/null || cat $EVR/$HOST/user.since 2>/dev/null)
  [[ -n $N && -n $S ]] || { print -r -- "STOP: run user $HOST first"; exit 1; }
  clean $PY -I $HD/judge697.py $HOST $P $EVR/$HOST $QUIET $N $S | tee $EVR/$HOST/judge.txt
  R=$(grep -o '^RESULT .*' $EVR/$HOST/judge.txt)
  [[ $R == *PASS ]]; ck $? judge-$HOST "$R"
  if [[ $R == *WAIT ]]; then nx="wait 2 minutes, then: zsh $THIS judge $HOST"
  elif [[ $HOST == dsh && ! -s $EVR/dsh/pause.done ]] && grep -q 'pause-turns: FAIL' $EVR/dsh/judge.txt; then nx="zsh $THIS dsh-pause"
  else i=${HOSTS[(i)$HOST]}; nx=$( (( i < $#HOSTS )) && print "zsh $THIS trust ${HOSTS[i+1]}" || print "zsh $THIS cleanup    (after the team has the judge outputs)"); fi
  verdict judge "$nx" "$nx    (and report this output to the team)" ;;

diag)
  need_host; P=$(proj $HOST)
  say "diag $HOST (Main, read only, seconds). Dialog: none. Network: none. Scrubbed records of the last run: the project's .graphtraj, Main's copy (evidence/$HOST/project-graphtraj-copy), the driver timeline, the host's own output records and stderr."
  clean $PY -I $HD/diag697.py $HOST $EVR/$HOST $H $VALS $P/.graphtraj $EVR/$HOST/project-graphtraj-copy; ck $? diag-ran "diag697.py"
  verdict diag "report this output to the team" "report this output to the team" ;;

cleanup)
  say "cleanup (Main). Removes the agy Sidecar entry through the public uninstall, then ROOT, the empty project and each host project, only with this script's mark."
  P=$(proj agy)
  if [[ -f $P/$MARK && -x $PY ]]; then (cd $P && clean $PY -m graphtraj.runtimes.antigravity.host uninstall --project $P $GEM >/dev/null 2>&1); ck $? cleanup-agy-sidecar "antigravity.host uninstall --project ${P:t}"; fi
  for v in ${ALL_HOSTS/(#m)*/$(proj $MATCH)} $PE $ROOT; do if [[ -f $v/$MARK ]]; then rm -rf $v; ck $? cleanup "$v removed"; else print -r -- "  $v: no mark or absent, left alone"; fi; done
  print -r -- "  kept: $VALS (delete it yourself when the Task is done) and <Harness>/tmp/699/backup and every older tmp/*/backup (production rollback, never touched here)"
  verdict cleanup "zsh $WT/scripts/adopt-699/steps.zsh 00    (after a PASS of auto; then W, I, V and, after acceptance, C)" "report this output to the team" ;;

*) print -r -- "usage: zsh $THIS values|preflight|setup|probe|trust <host>|launch <host>|user <host>|dsh-pause|judge <host>|cleanup   (hosts: ${ALL_HOSTS[*]})"; exit 2 ;;
esac
