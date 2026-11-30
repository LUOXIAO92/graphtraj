#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 676 Main-run steps: prepare, and afterwards judge, the real acceptance of the Antigravity notice push in the
# user's OWN interactive `agy` CLI session, with the agentapi context the 674/675 hosts get from the workspace
# hooks' one-time guidance and a standard-sandbox register_agentapi.py handshake: (A) graftling's independent host
# (graftling GNEW, 674) and (B) GraphTraj's Main host (GraphTraj TCOMMIT: 668 + 673 + 674 bundle + 675, with GNEW).
# (C) 668's hard check: 672's retained real-host RESULT c (reused) plus a quick non-agy regression in setup.
# The user's session is in README.md ("THE USER'S SESSION"); setup prints it with the real paths and commands.
# RED LINE: nothing here starts Antigravity or a session of it. No step runs `agy` or any subcommand of it (not even
# --version), `agy acp`, agentapi, ConversationService or the google-antigravity SDK. preflight only LOOKS UP `agy` and
# `claude` on PATH (zsh `whence -p`). Both projects are configured with --no-sidecar: nothing is written to ~/.gemini.
# The managed Sidecar is checked only against scratch --gemini-config-dir directories under ROOT.
# Run one step at a time:  zsh <this file> <STEP>     order: preflight -> setup -> (user) -> judge -> cleanup
#   preflight  Who: Main. Read only. Dialog: none. Network: none. <10 s. zsh; TMPDIR outside the Harness; graftling GNEW
#              in <Harness>/.graphtraj/core/worktrees/graftling-dev's repository and GraphTraj TCOMMIT here; the Python
#              that builds the wheels (setuptools >= 77); /usr/bin/python3 (the guided handshake's interpreter); agy
#              and claude on PATH (lookup only); ROOT and both projects absent or made by this script; no ancestor of a
#              project holds .agents, AGENTS.md, GEMINI.md, .git, .graphtraj or .claude; no host live in them.
#   setup      Who: Main. Dialog: none. Login: your Claude Code login (the two `claude -p` probes only). Network: PyPI
#              (dependencies), Claude (the probes). ~2-3 min. Wheels from `git archive` of GNEW and TCOMMIT into ROOT
#              (<Harness>/tmp/676/verify), a venv there, each installed package identical to its commit's source.
#              /tmp/graftling-676: graftling's host (configuration --write --no-sidecar). /tmp/graphtraj-676: a git
#              project, public `graphtraj setup`, roles.yml (member role probe676.engineer: runtime claude, model
#              MODEL, no connection, as 673 allows), task_graph.exempt_tasks ["516"], probe Task 1 (ready) through the
#              public CLI, GraphTraj's host (configuration --write --no-sidecar); graphtraj doctor must pass. 668: the
#              public `graphtraj task register` refuses 517 (no dependencies), accepts 516 (exempt) and 518 (deps 1).
#              Each project: register_agentapi.py in its plugin, runnable by /usr/bin/python3 -I and failing closed
#              without ANTIGRAVITY_*; .claude/settings.json allowing only `Bash(sleep 60)`; .verify-676/ with the
#              hook capture676.py (group capture-676 BESIDE the product's group, kept by a re-run of configuration
#              --write) and token_scan676.py. The managed Sidecar, per host, in a scratch project and a scratch
#              --gemini-config-dir: sidecar.json holds only command/args/restart_policy on-failure/description (no
#              cwd), args run `<host module> sidecar --project <abs project>`, config.json enables it and keeps an
#              unrelated key and Sidecar; uninstall removes exactly that entry and directory. Then ONE `claude -p` probe
#              per project. Prints the user's session LAST before the verdict.
#   judge      Who: Main, after the user's two sessions (agy exited). Dialog: none. Network: none. <30 s. Reads product
#              records (host.log, Agent records, GraphTraj's Main queue, Worldline, public `graphtraj task graph`),
#              capture-676's records, each project's .verify-676/token-scan.json, the conversation transcript named
#              by the hooks' transcriptPath (read only; copied to the git-ignored evidence) and, if the user saved one,
#              <project>/676-session.txt (optional). Copies them to evidence/live/<g|t>/; prints FACT/CHECK/VERDICT.
#   cleanup    Who: Main, after judge. Dialog: none. Removes only ROOT and the two projects, each only with this
#              script's mark. Never touches <Harness>/tmp/676/backup, <Harness>/tmp/662/backup or ~/.gemini.
# VERDICT (judge) PASS only when RESULT a, b and c pass (judge676.py; README "What judge checks").
# Credentials: every started process gets an ALLOWLIST environment (clean(): HOME USER PATH TERM TMPDIR LANG); cred_guard
# STOPs if a credential- or provider-like name is in it (names only).
# Evidence: scripts/verify-676/evidence/ (git-ignored). A re-run of setup or judge renames an earlier run's evidence.
# Rehearsal knobs (Engineer only; Main leaves them unset): V676_G (graftling checkout), V676_ROOT, V676_PG, V676_PT,
# V676_EVIDENCE, V676_DEPS (dependencies offline through a .pth file), V676_CLAUDE (stand-in claude for the probe),
# V676_HOME (a scratch HOME given to every started process).
emulate -L zsh
setopt pipe_fail no_unset extended_glob
TASK=676
THIS=${0:A}
SD=${0:A:h}
WT=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel 2>/dev/null)
H=${WT:h:h:h:h}                                     # the Harness holds this Worktree at .graphtraj/core/worktrees/<name>
STEP=${1:-}
path=($HOME/.local/bin /opt/homebrew/bin /usr/local/bin $path)
CONDA=$HOME/miniconda3/bin/python3.13
[[ -x $CONDA ]] || CONDA=/usr/bin/python3
G=${V676_G:-$H/.graphtraj/core/worktrees/graftling-dev}
GNEW=d5445ad791713f6997a04bad1ae3c1f8d5b0005a       # graftling dev: 674 r3 + 677 (agy agentapi send-message; guide command on its own lines)
TCOMMIT=3adf26cbd4ad28341cd07b286f62df1f51cbc808    # GraphTraj dev candidate: 668 + 673 + 674 bundle + 675 + 677 bundle
MODEL=claude-sonnet-5-5                             # bare version-pinned Claude model, no connection (673)
ROOT=${V676_ROOT:-$H/tmp/676/verify}
VENV=$ROOT/venv
PY=$VENV/bin/python
PG=${V676_PG:-/tmp/graftling-676}
PT=${V676_PT:-/tmp/graphtraj-676}
DEPS=${V676_DEPS:-}
EV=${V676_EVIDENCE:-$SD/evidence}/live
MARK=.made-by-verify-676
HELPER=$SD/judge676.py
GCHANNEL=$PG/.agents-control/live/channel.json
TCHANNEL=$PT/.graphtraj/antigravity-host/live/channel.json
ROLE=probe676.engineer
REUSED=$H/.graphtraj/core/state/tasks/672-antigravity-notice-and-graph-check-adoption/realhost/main-raw/main-console-judge-1.txt

next() { print -- "\n==> next (paste as is): $*"; }
keep_aside() { [[ -e $1 ]] || return 0; local aside=$1.before-$(date +%Y%m%dT%H%M%S); mv $1 $aside && print -r -- "evidence of an earlier run kept as $aside"; }
say()  { print -- "\n### $*"; }
clean() { env -i HOME=${V676_HOME:-$HOME} USER=${USER:-} PATH=${(j.:.)path} TERM=${TERM:-xterm} TMPDIR=${TMPDIR:-/tmp} LANG=${LANG:-en_US.UTF-8} "$@"; }
cred_guard() {
  local names; names=$(clean env | cut -d= -f1 | grep -E '(KEY|TOKEN|SECRETS?|PASSWORD|CREDENTIALS?)$|_AUTH|_BASE_URL$|^(ANTHROPIC_|OPENAI_|DEEPSEEK_|CODEX_|CLAUDE_CODE_USE_|GEMINI_|GOOGLE_|ANTIGRAVITY_|GRAFTLING_|GRAPHTRAJ_|PIP_|UV_)' | tr '\n' ' ')
  [[ -z $names ]] || { print -r -- "STOP: credential-like names in the clean environment: $names"; exit 97; }
}
gg() { clean GIT_TERMINAL_PROMPT=0 git "$@"; }
ck() { [[ $1 == 0 ]] && print -r -- "CHECK $TASK $2: PASS${3:+ ($3)}" || print -r -- "CHECK $TASK $2: FAIL${3:+ ($3)}"; }
helper() { clean $PY -I $HELPER "$@"; }
check_tmp() { [[ ${${TMPDIR:-/tmp}:A} != ${H:A}(|/*) ]]; }
ours() { [[ ! -e $1 || -f $1/$MARK ]]; }
mark() { mkdir -p $1 && print -r -- "made by scripts/verify-676/steps.zsh setup at $(date '+%Y-%m-%dT%H:%M:%S%z')" > $1/$MARK; }
inside() { local p=$1 d; shift; for d in "$@"; do [[ $p == $d/* || $p == /private$d/* ]] && return 0; done; return 1; }
stray() {
  local d=${1:A:h} found=() n
  while :; do
    for n in .agents AGENTS.md GEMINI.md .git .graphtraj .claude; do [[ -e $d/$n ]] && found+=$d/$n; done
    [[ $d == / ]] && break; d=${d:h}
  done
  print -r -- "${found[*]:-}"
}
sleep_allowed() { mkdir -p $1/.claude && print -r -- '{"permissions": {"allow": ["Bash(sleep 60)"]}}' > $1/.claude/settings.json; }
# the command the product's hooks guide the conversation to run, from the installed product itself
guided() {
  if [[ $1 == g ]]; then clean $PY -I -c 'import shlex, sys; from pathlib import Path
from graftling.antigravity.host import guided_command, project_configuration
from graftling.antigravity.plugin import shell_command
print(shell_command(guided_command(Path(sys.argv[1]), project_configuration(Path(sys.argv[1])))))' $PG
  else clean $PY -I -c 'import sys; from pathlib import Path
from graphtraj.runtimes.antigravity.host import guided_command
from graftling.antigravity.plugin import shell_command
print(shell_command(guided_command(Path(sys.argv[1]))))' $PT; fi
}

preflight() {
  local fails=0 r v found
  say "676 preflight (read only)"
  print -r -- "Worktree: $WT | Harness: $H | knobs: ${V676_G:+V676_G }${V676_ROOT:+V676_ROOT }${V676_PG:+V676_PG }${V676_PT:+V676_PT }${V676_EVIDENCE:+V676_EVIDENCE }${V676_DEPS:+V676_DEPS }${V676_CLAUDE:+V676_CLAUDE }${V676_HOME:+V676_HOME }(none means Main's run)"
  [[ -n $ZSH_VERSION ]]; r=$?; ck $r preflight-zsh "zsh $ZSH_VERSION"; (( fails += r ))
  check_tmp; r=$?; ck $r preflight-tmpdir "TMPDIR ${TMPDIR:-/tmp} outside the Harness"; (( fails += r ))
  cred_guard
  [[ $(gg -C $G cat-file -t $GNEW 2>/dev/null) == commit ]]; r=$?
  ck $r preflight-graftling "graftling $GNEW in $G: $(gg -C $G log -1 --format=%s $GNEW 2>/dev/null | cut -c1-90)"; (( fails += r ))
  [[ $(gg -C $WT cat-file -t $TCOMMIT 2>/dev/null) == commit ]]; r=$?
  ck $r preflight-graphtraj "GraphTraj $TCOMMIT: $(gg -C $WT log -1 --format=%s $TCOMMIT 2>/dev/null | cut -c1-90)"; (( fails += r ))
  v=$(clean $CONDA -I -c 'import sys, setuptools, venv; print(sys.version.split()[0], setuptools.__version__)' 2>&1)
  clean $CONDA -I -c 'import sys, setuptools; sys.exit(not (sys.version_info >= (3, 12) and int(setuptools.__version__.split(".")[0]) >= 77))' 2>/dev/null
  r=$?; ck $r preflight-python "$CONDA: Python and setuptools $v"; (( fails += r ))
  v=$(clean /usr/bin/python3 -I -c 'import sys; print(sys.version.split()[0]); sys.exit(sys.version_info < (3, 9))' 2>&1); r=$?
  ck $r preflight-system-python "/usr/bin/python3 $v (runs the plugins' stdlib-only register_agentapi.py in the standard sandbox)"; (( fails += r ))
  print -r -- "  agy on PATH (lookup only, not executed): $(whence -p agy || print -r -- 'not found')"
  print -r -- "  claude on PATH (lookup only, not executed): $(whence -p claude || print -r -- 'not found')"
  for v in $ROOT $PG $PT; do
    ours $v; r=$?; ck $r preflight-target "$v $([[ -e $v ]] && print 'exists, made by this script' || print absent)"; (( fails += r ))
  done
  for v in $PG $PT; do
    found=$(stray $v); [[ -z $found ]]; r=$?; ck $r preflight-isolated "${v}: ancestors hold ${found:-none of .agents AGENTS.md GEMINI.md .git .graphtraj .claude}"; (( fails += r ))
  done
  for v in $GCHANNEL $TCHANNEL; do
    [[ ! -e $v ]]; r=$?; ck $r preflight-no-live-host "$v $([[ -e $v ]] && print 'LIVE: end the agy session first' || print absent)"; (( fails += r ))
  done
  [[ -f $REUSED ]]; r=$?; ck $r preflight-reused-668 "672's retained real-host judge (RESULT c) readable: ${REUSED#$H/}"; (( fails += r ))
  return $fails
}

user_steps() {
  local text; text=$(sed -n '/^<!-- user-steps -->$/,/^<!-- \/user-steps -->$/p' $SD/README.md | sed -e '1d' -e '$d')
  text=${text//\/tmp\/graftling-676/$PG}; text=${text//\/tmp\/graphtraj-676/$PT}
  local ga gb; ga=$(guided g); gb=$(guided t)
  text=${text//'<GUIDED-A>'/$ga}; text=${text//'<GUIDED-B>'/$gb}
  print -r -- $text
}

# The managed Sidecar of host $1 (g|t) in a scratch project and a scratch --gemini-config-dir (never ~/.gemini).
sidecar_check() {
  local v=$1 mod plug proj gem id out r
  if [[ $v == g ]]; then mod=graftling.antigravity.host plug=graftling; else mod=graphtraj.runtimes.antigravity.host plug=graphtraj; fi
  proj=$ROOT/sidecar-check/$v-project gem=$ROOT/sidecar-check/$v-gemini
  rm -rf $ROOT/sidecar-check/$v-*; mkdir -p $proj $gem
  helper sidecar-seed $gem > /dev/null
  # graftling names the project by os.path.abspath, GraphTraj by Path.resolve (each host's sidecar_id input)
  pform=$(clean $PY -I -c 'import os, sys; from pathlib import Path; print(os.path.abspath(sys.argv[2]) if sys.argv[1] == "g" else Path(sys.argv[2]).resolve())' $v $proj)
  id=$(clean $PY -I -c 'import sys; from graftling.antigravity import sidecar_id; print(sidecar_id(sys.argv[1], sys.argv[2]))' $plug $pform)
  (cd $proj && clean $PY -m $mod configuration --project $proj --write --gemini-config-dir $gem) > $ROOT/sidecar-check/$v-write.json 2>&1; r=$?
  out=$(clean $PY -I -c 'import json, sys; listed = json.load(open(sys.argv[1])); outside = [p for p in listed if not any(p.startswith(d) for d in sys.argv[2:])]; print(len(listed), "paths written; outside the scratch project and gemini dir:", outside); sys.exit(bool(outside))' $ROOT/sidecar-check/$v-write.json $proj /private$proj $gem /private$gem 2>&1); (( r |= $? ))
  ck $r setup-$v-sidecar-write "configuration --write --gemini-config-dir <scratch>: $out"; (( fails += r ))
  out=$(helper sidecar-written $gem $id $pform $mod); r=$?
  ck $r setup-$v-sidecar-contract "$out"; (( fails += r ))
  (cd $proj && clean $PY -m $mod uninstall --project $proj --gemini-config-dir $gem) > $ROOT/sidecar-check/$v-uninstall.json 2>&1; r=$?
  out=$(helper sidecar-removed $gem $id $ROOT/sidecar-check/$v-uninstall.json); (( r |= $? ))
  ck $r setup-$v-sidecar-uninstall "uninstall --gemini-config-dir <scratch>: $out"; (( fails += r ))
}

case $STEP in
preflight)
  preflight; fails=$?
  if (( fails == 0 )); then print -r -- ''; print -r -- "VERDICT 676 preflight: PASS"; next "zsh $THIS setup"
  else print -r -- ''; print -r -- "VERDICT 676 preflight: FAIL ($fails checks failed; nothing was changed)"; next "report this output to the team"; fi
  ;;
setup)
  preflight || { print -r -- ''; print -r -- "VERDICT 676 setup: FAIL (preflight failed; nothing was changed)"; next "report this output to the team"; exit 1; }
  fails=0
  mkdir -p $EV; keep_aside $EV/setup-facts.txt; : > $EV/setup-facts.txt
  say "candidates: wheels from git archive of graftling $GNEW and GraphTraj $TCOMMIT, venv $VENV"
  mark $ROOT; rm -rf $ROOT/src-graftling $ROOT/src-graphtraj $ROOT/wheels $ROOT/sidecar-check $VENV; mkdir -p $ROOT/src-graftling $ROOT/src-graphtraj $ROOT/wheels
  gg -C $G archive $GNEW | tar -x -C $ROOT/src-graftling && gg -C $WT archive $TCOMMIT | tar -x -C $ROOT/src-graphtraj; r=$?
  ck $r setup-sources "git archive of graftling $GNEW and GraphTraj $TCOMMIT into $ROOT"; (( fails += r ))
  for v in $ROOT/src-graftling $ROOT/src-graphtraj; do
    (cd $ROOT && clean $CONDA -m pip wheel --no-deps --no-build-isolation --disable-pip-version-check --no-cache-dir -q -w $ROOT/wheels $v) 2>&1 | grep -v 'Caches/pip' | tail -5
  done
  wheels=($ROOT/wheels/graftling-*.whl(N) $ROOT/wheels/graphtraj-*.whl(N))
  (( ${#wheels} == 2 )); r=$?; ck $r setup-wheels "${wheels:t}"; (( fails += r ))
  for v in $wheels; do print -r -- "wheel ${v:t} sha256 $(shasum -a 256 $v | cut -d' ' -f1)" | tee -a $EV/setup-facts.txt; done
  clean $CONDA -m venv $VENV; r=$?; ck $r setup-venv "$CONDA -m venv $VENV"; (( fails += r ))
  if [[ -n $DEPS ]]; then
    clean $PY -m pip install -q --disable-pip-version-check --no-cache-dir --no-deps --no-index $wheels 2>&1 | grep -v 'Caches/pip'
    print -r -- $DEPS > $(clean $PY -I -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')/zz-verify-676-deps.pth
  else
    clean $PY -m pip install -q --disable-pip-version-check --no-cache-dir $wheels 2>&1 | grep -v 'Caches/pip'
  fi
  site=$(clean $PY -I -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
  v=$(cd $ROOT && clean $PY -I -c 'import graftling, graphtraj, yaml; print(graftling.__version__, graftling.__file__, graphtraj.__file__)' 2>&1)
  [[ $v == *$site/graftling/*$site/graphtraj/* ]]; r=$?; ck $r setup-import "$v"; (( fails += r ))
  diff -rq -x __pycache__ $ROOT/src-graftling/src/graftling $site/graftling > $ROOT/diff-graftling.txt 2>&1; r=$?
  ck $r setup-installed-graftling "installed graftling/ vs $GNEW src/graftling: $(wc -l < $ROOT/diff-graftling.txt | tr -d ' ') differences"; (( fails += r ))
  diff -rq -x __pycache__ $ROOT/src-graphtraj/src/graphtraj $site/graphtraj > $ROOT/diff-graphtraj.txt 2>&1; r=$?
  ck $r setup-installed-graphtraj "installed graphtraj/ vs $TCOMMIT src/graphtraj: $(wc -l < $ROOT/diff-graphtraj.txt | tr -d ' ') differences"; (( fails += r ))
  clean $PY -m pip list --disable-pip-version-check 2>/dev/null | tee -a $EV/setup-facts.txt | grep -iE '^(graftling|graphtraj|pyyaml|websockets|click) '

  for v in $PG $PT; do
    if [[ -e $v ]]; then rm -rf $v; [[ ! -e $v ]]; r=$?; ck $r setup-reset "$v from an earlier setup removed"; (( fails += r )); fi
  done

  say "(A) graftling's independent host project $PG (--no-sidecar: nothing in ~/.gemini)"
  mark $PG; sleep_allowed $PG
  (cd $PG && clean $PY -m graftling.antigravity.host configuration --project $PG --write --no-sidecar) > $ROOT/conf-g.txt 2>&1; r=$?
  out=$(clean $PY -I -c 'import json, sys; listed = json.load(open(sys.argv[1])); outside = [p for p in listed if not any(p.startswith(d) for d in sys.argv[2:])]; print(len(listed), "paths, outside the project:", outside); sys.exit(bool(outside))' $ROOT/conf-g.txt $PG /private$PG 2>&1); (( r |= $? ))
  ck $r setup-g-configuration "configuration --write --no-sidecar: $out"; (( fails += r ))

  say "(B) GraphTraj Main host project $PT (--no-sidecar: nothing in ~/.gemini)"
  mark $PT; sleep_allowed $PT
  (cd $PT && gg init -q -b main && print -r -- "# 676 probe" > README.md && print -r -- "$MARK" > .gitignore \
     && gg add README.md .gitignore .claude/settings.json && gg -c user.name=verify-676 -c user.email=verify-676@invalid commit -qm "676 probe") ; r=$?
  ck $r setup-t-git "git project with .claude/settings.json committed (the member's Worktree gets it)"; (( fails += r ))
  v=$(print y | (cd $PT && clean $VENV/bin/graphtraj setup 2>&1) | tail -3); r=$?
  ck $r setup-t-graphtraj-setup "graphtraj setup: ${v//$'\n'/ | }"; (( fails += r ))
  (cd $PT && clean $PY -I - $PT $MODEL $ROLE <<'EOF') > $ROOT/prepare-t.txt 2>&1; r=$?
import subprocess, sys, yaml
from pathlib import Path
from graphtraj.configuration.project_roles import roles_file
project, model, role = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
group, name = role.split('.')
roles_file(project).write_text(yaml.safe_dump({'roles': {group: {name: {
    'runtime': 'claude', 'model': model, 'reports': ['engineer.md']}}}, 'role_tree': {role: {}}}, sort_keys=False))
configs = [path for path in (project / '.graphtraj' / 'core' / 'config.yml', project / '.graphtraj' / 'config.yml') if path.is_file()]
config = configs[0] if configs else project / '.graphtraj' / 'core' / 'config.yml'
document = (yaml.safe_load(config.read_text()) if config.is_file() else None) or {}
document['task_graph'] = {'exempt_tasks': ['516']}
config.write_text(yaml.safe_dump(document, sort_keys=False))
print(f'roles {roles_file(project)}: {role} runtime claude model {model}, no connection; config {config}: task_graph {document["task_graph"]}')
work = project / '.graphtraj' / 'probe-676'
work.mkdir(parents=True, exist_ok=True)
body = ('---\ndifficulty: low\ndifficulty_reason: 676 probe\nexecution_budget:\n  estimated_minutes:\n    total: 10\n'
        '  estimation_note: 676 probe\n  planned_sessions:\n    engineer: 1\n  correction_rounds: 0\n'
        '  on_exceed: Notify the caller\n---\n# notice-probe\n\nOne member waits, reports and ends.\n')
(work / 'register-1.yml').write_text(yaml.safe_dump({'task_id': '1', 'task_name': 'notice-probe', 'source': 'local:676-1',
    'title': 'notice-probe', 'body': body, 'dependencies': [], 'schema_version': 2, 'parent_id': None,
    'disposition': 'active', 'replaced_by': [], 'retirement_reason': None}))
(work / 'state-1.yml').write_text(yaml.safe_dump({'task_id': '1', 'status': 'ready', 'active_team_ordinal': None,
    'worktree': None, 'branch': None, 'current_candidate': None, 'caused_by_event_ids': [],
    'evidence_refs': ['.graphtraj/probe-676/evidence.md']}))
(work / 'evidence.md').write_text('676 probe.\n')
rc = 0
graphtraj = str(Path(sys.executable).parent / 'graphtraj')
for argv in ((graphtraj, 'task', 'register', '--task-file', str(work / 'register-1.yml')),
             (graphtraj, 'task', 'update', '--state-file', str(work / 'state-1.yml'))):
    done = subprocess.run(argv, cwd=project, capture_output=True, text=True)
    print(f'{" ".join(argv[1:3])} 1: exit {done.returncode} {(done.stdout + done.stderr).strip()[-160:]}')
    rc |= done.returncode
sys.exit(rc)
EOF
  ck $r setup-t-probe "$(tr '\n' ' ' < $ROOT/prepare-t.txt | cut -c1-500)"; (( fails += r ))
  v=$(cd $PT && clean $VENV/bin/graphtraj doctor 2>&1); [[ $v == *'roles: OK'* ]]; r=$?
  ck $r setup-t-doctor "graphtraj doctor in $PT (role without connection, model $MODEL): ${v//$'\n'/ | }"; (( fails += r ))

  say "(C) 668 quick regression through the public graphtraj task register (no agy): 517 refused, 516 exempt, 518 positive control"
  (cd $PT && clean $PY -I - $PT <<'EOF') > $ROOT/regression-668.txt 2>&1; r=$?
import subprocess, sys, yaml
from pathlib import Path
project = Path(sys.argv[1])
work = project / '.graphtraj' / 'probe-676'
graphtraj = str(Path(sys.executable).parent / 'graphtraj')
expect = {'516': ([], 0), '517': ([], 1), '518': (['1'], 0)}
rc = 0
for task_id, (dependencies, refused) in expect.items():
    body = (f'---\ndifficulty: low\ndifficulty_reason: 676 probe\nexecution_budget:\n  estimated_minutes:\n    total: 1\n'
            f'  estimation_note: 676 probe\n  planned_sessions:\n    engineer: 1\n  correction_rounds: 0\n'
            f'  on_exceed: Notify the caller\n---\n# probe-{task_id}\n\n676 probe Task {task_id}.\n')
    (work / f'register-{task_id}.yml').write_text(yaml.safe_dump({'task_id': task_id, 'task_name': f'probe-{task_id}',
        'source': f'local:676-{task_id}', 'title': f'Probe {task_id}', 'body': body, 'dependencies': dependencies,
        'schema_version': 2, 'parent_id': None, 'disposition': 'active', 'replaced_by': [], 'retirement_reason': None}))
    done = subprocess.run((graphtraj, 'task', 'register', '--task-file', str(work / f'register-{task_id}.yml')),
                          cwd=project, capture_output=True, text=True)
    text = ' '.join((done.stdout + done.stderr).split())
    ok = (done.returncode != 0 and 'no upstream dependencies' in text) if refused else done.returncode == 0
    rc |= not ok
    verdict = ('refused' if done.returncode else 'accepted')
    print(f'668 {task_id} {verdict} (dependencies {dependencies}; expected {"refused" if refused else "accepted"}): exit '
          f'{done.returncode}{": " + text[-320:] if done.returncode else ""}')
sys.exit(rc)
EOF
  cat $ROOT/regression-668.txt | tee -a $EV/setup-facts.txt
  ck $r setup-t-668 "516 (exempt) and 518 (deps 1) accepted, 517 (no deps) refused with 'no upstream dependencies'"; (( fails += r ))
  v=$(cd $PT && clean $VENV/bin/graphtraj task graph --view full 2>&1 | clean $PY -I -c 'import sys, yaml; g = yaml.safe_load(sys.stdin) or {}; print(sorted((str(t["task_id"]), t.get("status"), [str(d) for d in t.get("dependencies") or []]) for t in g.get("tasks") or []))')
  [[ $v == *"('1', 'ready', [])"* && $v == *"('516',"* && $v == *"('518',"*"['1']"* && $v != *"('517',"* ]]; r=$?
  ck $r setup-t-graph "public task graph: $v"; (( fails += r ))
  (cd $PT && clean $PY -m graphtraj.runtimes.antigravity.host configuration --project $PT --write --no-sidecar) > $ROOT/conf-t.txt 2>&1; r=$?
  out=$(clean $PY -I -c 'import json, sys; listed = json.load(open(sys.argv[1])); outside = [p for p in listed if not any(p.startswith(d) for d in sys.argv[2:])]; print(len(listed), "paths, outside the project:", outside); sys.exit(bool(outside))' $ROOT/conf-t.txt $PT /private$PT 2>&1); (( r |= $? ))
  ck $r setup-t-configuration "configuration --write --no-sidecar: $out"; (( fails += r ))

  say "the managed Sidecar of each host, in a scratch project and scratch --gemini-config-dir under $ROOT/sidecar-check (never ~/.gemini)"
  sidecar_check g; sidecar_check t

  say "register_agentapi.py in each plugin: stdlib only under /usr/bin/python3 -I; without ANTIGRAVITY_* it fails closed and names no value"
  for v in g t; do
    if [[ $v == g ]]; then proj=$PG plug=graftling; else proj=$PT plug=graphtraj; fi
    script=$proj/.agents/plugins/$plug/register_agentapi.py
    cmd=$(guided $v)
    out=$(cd $proj && env -i PATH=/usr/bin:/bin HOME=${V676_HOME:-$HOME} /bin/sh -c "$cmd" 2>&1); r=$?
    [[ -f $script && $cmd == "/usr/bin/python3 -I "*/.agents/plugins/$plug/register_agentapi.py" --config "* && $r == 1&& $out == 'register-agentapi failed: invalid-input: This environment lacks agentapi, ANTIGRAVITY_LS_ADDRESS, ANTIGRAVITY_CSRF_TOKEN'* ]]; r=$?
    ck $r setup-$v-register-script "guided command: $cmd | run without ANTIGRAVITY_*: ${out//$'\n'/ | }"; (( fails += r ))
    print -r -- "guided $v: $cmd" >> $EV/setup-facts.txt
  done

  say "claude -p probe in each project: the Claude Runtime of the child (A) and the member (B) answers with its model and login"
  C=${V676_CLAUDE:-$(whence -p claude)}
  for v in g t; do
    if [[ $v == g ]]; then proj=$PG word=READY-676-G margs=(); else proj=$PT word=READY-676-T margs=(--model $MODEL); fi
    (cd $proj && print -r -- "Reply with exactly one line: $word and your model id. Use no tool." | clean /usr/bin/perl -e 'alarm shift; exec @ARGV' 120 $C -p $margs --output-format stream-json --verbose > $ROOT/probe-$v.jsonl 2>&1)
    ans=$(clean $CONDA -I -c 'import json, re, sys
init, result = {}, ""
for line in open(sys.argv[1], errors="replace"):
    try: r = json.loads(line)
    except ValueError: continue
    if r.get("type") == "system" and r.get("subtype") == "init": init = r
    if r.get("type") == "result": result = str(r.get("result", ""))
word = re.search(r"READY-676-[GT]", result)
print("reply %s | model %s | apiKeySource %s" % (word[0] if word else "NONE", init.get("model"), init.get("apiKeySource")))' $ROOT/probe-$v.jsonl 2>&1)
    m=${${ans#*| model }%% |*}
    [[ $ans == "reply $word |"* && $ans == *"| apiKeySource none" && -n $m && $m != None && ( $v == g || $m == $MODEL ) ]]; r=$?
    ck $r setup-$v-claude-probe "claude -p in $proj ($([[ $v == g ]] && print -r -- "Claude Code's default model" || print -r -- "--model $MODEL")): $ans"; (( fails += r ))
  done

  say "capture-676 beside the product's hook group in each project, kept by a re-run of configuration --write --no-sidecar"
  for v in g t; do
    if [[ $v == g ]]; then proj=$PG plug=graftling channel=$GCHANNEL mod=graftling.antigravity.host
    else proj=$PT plug=graphtraj channel=$TCHANNEL mod=graphtraj.runtimes.antigravity.host; fi
    hooks=$proj/.agents/plugins/$plug/hooks.json
    mkdir -p $proj/.verify-676 && cp $SD/capture676.py $SD/token_scan676.py $proj/.verify-676/
    before_product=$(helper groups $hooks)
    helper add-capture $hooks $PY $proj/.verify-676/capture676.py $proj/.verify-676/hooks.jsonl $channel $mod
    before=$(helper groups $hooks)
    (cd $proj && clean $PY -m $mod configuration --project $proj --write --no-sidecar) > /dev/null 2>&1
    after=$(helper groups $hooks)
    [[ $before == $after && $after == *"$before_product"* && $after == *'capture-676 '* ]]; r=$?
    ck $r setup-$v-capture-kept "product group unchanged by the capture, both kept by the re-run: ${after//$'\n'/ ; }"; (( fails += r ))
    out=$(helper same-matchers $hooks); r=$?; ck $r setup-$v-capture-matcher "$out"; (( fails += r ))
    out=$(print -r -- "{\"conversationId\":\"setup-self-test\",\"transcriptPath\":\"$ROOT/capture-self-test.jsonl\",\"toolCall\":{\"name\":\"mcp_${plug}_${plug}_subagents\",\"args\":{\"action\":\"discover\"}}}" | (cd $proj/.agents/plugins/$plug && print -r -- '{"x": "WOKE-676-A"}' > $ROOT/capture-self-test.jsonl && clean $PY -I $proj/.verify-676/capture676.py PreToolUse $ROOT/capture-self-test-records.jsonl $channel $mod)); r=$?
    rec=$(clean $PY -I -c 'import json, sys; r = json.loads(open(sys.argv[1]).readline()); print(r["transcript"]["markers"]["woke_a"])' $ROOT/capture-self-test-records.jsonl 2>&1)
    [[ $r == 0 && $out == '{"decision": "allow"}' && $rec == 1 ]]; r=$?; ck $r setup-$v-capture-neutral "capture hook output for a host-tool PreToolUse: $out; transcript marker counted: $rec"; (( fails += r ))
    rm -f $ROOT/capture-self-test.jsonl $ROOT/capture-self-test-records.jsonl
    print -r -- "$v: $(cd $proj && find . -type f -not -path './.git/*' | grep -v '/__pycache__/' | sort | head -60 | tr '\n' ' ')" >> $EV/setup-facts.txt
  done
  if (( fails == 0 )); then
    say "THE USER'S SESSION (also README.md)"
    user_steps
    print -r -- ''; print -r -- "VERDICT 676 setup: PASS (both projects ready; the user's session above is next)"
    next "after the user's two sessions: zsh $THIS judge"
  else
    print -r -- ''; print -r -- "VERDICT 676 setup: FAIL ($fails checks failed; do not start the user's session)"
    next "report this output to the team"
  fi
  ;;
judge)
  cred_guard
  fails=0; mkdir -p $EV
  [[ -x $PY ]] || { print -r -- "STOP: no venv $VENV (setup has not run)"; print -r -- ''; print -r -- "VERDICT 676 judge: FAIL"; next "report this output to the team"; exit 1; }
  for v in g t; do
    if [[ $v == g ]]; then proj=$PG channel=$GCHANNEL; else proj=$PT channel=$TCHANNEL; fi
    say "judge $v: $proj"
    keep_aside $EV/$v; mkdir -p $EV/$v
    [[ -d $proj && ! -e $channel ]]; r=$?
    ck $r ${v}0-ended "project present, host channel gone (the session ended): $([[ -e $channel ]] && print 'channel LIVE' || print gone)"; (( fails += r ))
    if [[ $v == g ]]; then
      helper judge g $proj $EV/g 2>&1 | tee $EV/g/judgement.txt
    else
      (cd $PT && clean $VENV/bin/graphtraj task graph --view full 2>/dev/null) | clean $PY -I -c 'import json, sys, yaml; print(json.dumps(yaml.safe_load(sys.stdin) or {}, default=str))' > $EV/t/task-graph.json
      cp $REUSED $EV/t/672-main-console-judge-1.txt 2>/dev/null
      helper judge t $proj $EV/t $EV/t/task-graph.json $EV/setup-facts.txt $REUSED 2>&1 | tee $EV/t/judgement.txt
    fi
    labels=(a); [[ $v == t ]] && labels=(b c)
    for label in $labels; do grep -q "^RESULT $label PASS$" $EV/$v/judgement.txt || (( fails += 1 )); done
  done
  print -r -- ''; print -r -- "evidence: $EV/{g,t}/ ($(find $EV -type f | wc -l | tr -d ' ') files)"
  if (( fails == 0 )); then print -r -- ''; print -r -- "VERDICT 676 judge: PASS (criteria A, B and C)"
  else print -r -- ''; print -r -- "VERDICT 676 judge: FAIL ($fails results or session ends failed; see the CHECK and FACT lines)"; fi
  next "zsh $THIS cleanup"
  ;;
cleanup)
  fails=0
  for v in g t; do [[ -s $EV/$v/judgement.txt ]] || { print -r -- "STOP: judge has not copied the evidence of $v ($EV/$v/judgement.txt)"; fails=1; }; done
  for v in $GCHANNEL $TCHANNEL; do [[ -e $v ]] && { print -r -- "STOP: a host is still live ($v): end the agy session first"; fails=1; }; done
  (( fails == 0 )) || { print -r -- ''; print -r -- "VERDICT 676 cleanup: FAIL (nothing was removed)"; next "zsh $THIS judge"; exit 1; }
  for v in $ROOT $PG $PT; do
    if [[ -e $v && ! -f $v/$MARK ]]; then print -r -- "SKIP $v: not made by this script, left as is"; (( fails += 1 )); continue; fi
    rm -rf $v; [[ ! -e $v ]]; r=$?; ck $r cleanup-removed "$v"; (( fails += r ))
  done
  if (( fails == 0 )); then print -r -- ''; print -r -- "VERDICT 676 cleanup: PASS (venv root and both projects removed; evidence kept in $EV)"; next "none (done)"
  else print -r -- ''; print -r -- "VERDICT 676 cleanup: FAIL ($fails)"; next "report this output to the team"; fi
  ;;
*)
  print -r -- "usage: zsh $THIS preflight | setup | judge | cleanup"
  print -r -- ''; print -r -- "VERDICT 676: FAIL (unknown step '${STEP}')"; exit 2
  ;;
esac
