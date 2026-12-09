#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 704 scope 2: real-host checks of graphtraj 0.14.1 | graftling 0.14.1 as installed in <Harness>/.venv-runtime
# (RT, upgraded by scripts/adopt-704) with the real Claude Code 2.1.340 of this machine. Spec:
# docs/specs/claude-host-tool-run-and-setup-ux.md §3.3, docs/specs/execution-budget-and-issue-backup-rendering.md.
# Nothing here writes ~/.claude.json, a trust store, a user setting, Conda or system Python; the Harness is only read
# (doctor, runtimes, plugin validate). Projects are /tmp/graphtraj-704-{claude,uninstall,empty}, each with this
# script's mark; evidence goes to <Harness>/tmp/704/verify (marked). Claude Code runs in a clean environment
# (HOME, USER, PATH, TERM, TMPDIR, LANG and the NAMES in VERIFY704_PASS_ENV, default none).
# Run one step at a time:  zsh <this file> <step>
#   preflight -> cli -> plugins -> roundtrip -> live -> cleanup   (then: zsh scripts/adopt-704/steps.zsh C)
# Every step is bounded, waits for all its work, leaves no process behind, prints CHECK/FACT lines, a VERDICT and
# LAST a ready-to-paste next command.
# Rehearsal knobs (Engineer only; Main leaves them unset): VERIFY704_H VERIFY704_RT VERIFY704_TMP VERIFY704_ROOT
#   VERIFY704_CLAUDE (adds --claude <path> where no Claude Code can be found; the auto-discovery check then FAILs)
#   VERIFY704_NO_CLAUDE=1 (skip what needs the real claude CLI; those checks print SKIP and the verdict says so)
emulate -L zsh
setopt pipe_fail no_unset extended_glob
TASK=704 WANT_CLAUDE=2.1.340 NEW=0.14.1
THIS=${0:A} SD=${0:A:h}
WT=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel 2>/dev/null)
H=${VERIFY704_H:-${WT:h:h:h:h}}
RT=${VERIFY704_RT:-$H/.venv-runtime} PY=${VERIFY704_RT:-$H/.venv-runtime}/bin/python GT=${VERIFY704_RT:-$H/.venv-runtime}/bin/graphtraj
TMPP=${VERIFY704_TMP:-/tmp}
ROOT=${VERIFY704_ROOT:-$H/tmp/704/verify}
P=$TMPP/graphtraj-704-claude PU=$TMPP/graphtraj-704-uninstall PE=$TMPP/graphtraj-704-empty
MARK=.made-by-verify-704
HOOKREL=.claude/skills/graphtraj-claude-host/hooks/host_context.mjs
STEP=${1:-}
CLAUDEARG=(); [[ -n ${VERIFY704_CLAUDE:-} ]] && CLAUDEARG=(--claude $VERIFY704_CLAUDE)
NOCLAUDE=${VERIFY704_NO_CLAUDE:-}
path=($HOME/.local/bin /opt/homebrew/bin /usr/local/bin $path)
OK=1 SKIPPED=0
clean() { env -i HOME=$HOME USER=${USER:-} PATH=${(j.:.)path} TERM=${TERM:-xterm} TMPDIR=${TMPDIR:-/tmp} LANG=${LANG:-en_US.UTF-8} "$@"; }
PASS_NAMES=(${=${VERIFY704_PASS_ENV:-}})
hclean() { local n kv=(); for n in $PASS_NAMES; do [[ -n ${(P)n:-} ]] && kv+=("$n=${(P)n}"); done; clean $kv "$@"; }
# bounded <seconds> clean|hclean <program> <args...>: the environment function runs perl, which runs the program
# under an alarm (a shell function cannot be perl's exec target).
bounded() { local s=$1 f=$2; shift 2; $f /usr/bin/perl -e 'alarm shift; exec @ARGV or die "cannot run $ARGV[0]: $!\n"' $s "$@"; }
gg() { clean GIT_TERMINAL_PROMPT=0 git "$@"; }
san() { sed "s#${H:A}#<Harness>#g; s#$H#<Harness>#g; s#${TMPP:A}#<TMP>#g; s#$HOME#<HOME>#g"; }
say() { print -- "\n### $*"; }
next() { print -- "\n==> next (paste as is): $*"; }
ck() { if [[ $1 == 0 ]]; then print -r -- "CHECK $TASK $2: PASS${3:+ ($3)}"; else print -r -- "CHECK $TASK $2: FAIL${3:+ ($3)}"; OK=0; fi; }
skip() { print -r -- "CHECK $TASK $1: SKIP (VERIFY704_NO_CLAUDE rehearsal; Main's run executes it)"; SKIPPED=1; }
verdict() {
  if (( OK )); then print -- "\nVERDICT $TASK $1: PASS$( (( SKIPPED )) && print ' (with SKIP lines: rehearsal only)')"; next "$2"; return 0; fi
  print -- "\nVERDICT $TASK $1: FAIL (see the FAIL lines)"; next "$3"; return 1
}
ours() { [[ ! -e $1 || -f $1/$MARK ]]; }
mark() { mkdir -p $1 && print -r -- "made by scripts/verify-704/steps.zsh at $(date '+%Y-%m-%dT%H:%M:%S%z')" > $1/$MARK; }
real_claude() { whence -p claude 2>/dev/null; }
# Register one probe Task through the public CLI: $1 project, $2 id, $3 front matter kind (budget|none|malformed).
register() {
  (cd $1 && clean $PY -I - $1 $2 $3 $GT <<'EOF')
import subprocess, sys, yaml
from pathlib import Path
project, task, kind, graphtraj = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
front = {'budget': ('---\ndifficulty: low\ndifficulty_reason: 704 probe\nexecution_budget:\n  estimated_minutes:\n'
                    '    total: 5\n  estimation_note: 704 probe\n  planned_sessions:\n    engineer: 1\n'
                    '  correction_rounds: 0\n  on_exceed: Notify the caller\n---\n'),
         'malformed': ('---\ndifficulty: low\ndifficulty_reason: 704 probe\nexecution_budget:\n  estimated_minutes:\n'
                       '    total: soon\n---\n'),
         'none': ''}[kind]
work = project / '.graphtraj' / 'probe-704'; work.mkdir(parents=True, exist_ok=True)
(work / f'register-{task}.yml').write_text(yaml.safe_dump({'task_id': task, 'task_name': f'probe-{kind}', 'source': f'local:704-{task}',
    'title': f'probe {kind}', 'body': front + f'# probe {kind}\n\n704 probe Task; nothing to deliver.\n', 'dependencies': [],
    'schema_version': 2, 'parent_id': None, 'disposition': 'active', 'replaced_by': [], 'retirement_reason': None}))
(work / f'state-{task}.yml').write_text(yaml.safe_dump({'task_id': task, 'status': 'ready', 'active_team_ordinal': None,
    'worktree': None, 'branch': None, 'current_candidate': None, 'caused_by_event_ids': [],
    'evidence_refs': ['.graphtraj/probe-704/evidence.md']}))
(work / 'evidence.md').write_text('704 probe.\n')
rc = 0
for argv in ((graphtraj, 'task', 'register', '--task-file', str(work / f'register-{task}.yml')),
             (graphtraj, 'task', 'update', '--state-file', str(work / f'state-{task}.yml'))):
    done = subprocess.run(argv, cwd=project, capture_output=True, text=True, timeout=60)
    print(f'{" ".join(argv[1:3])} {task}: exit {done.returncode} {(done.stdout + done.stderr).strip()[-160:]}')
    rc |= done.returncode
    if done.returncode: break
sys.exit(rc)
EOF
}
graph_budget() {  # $1 project -> "id:status:has_execution_budget ..."
  (cd $1 && clean $GT task graph --view full 2>&1) | clean $PY -I -c 'import sys, yaml; g = yaml.safe_load(sys.stdin) or {}; print(" ".join("%s:%s:%s" % (t["task_id"], t.get("status"), t.get("has_execution_budget")) for t in g.get("tasks") or []))'
}
GEM=(--gemini-config-dir $ROOT/gemini)   # uninstall reads an empty, isolated Antigravity config, never the user's
unset_project() { [[ -f $1/$MARK ]] || return 0; mkdir -p $ROOT/gemini; (cd $1 && clean $GT uninstall --project $1 $GEM --yes > /dev/null 2>&1); }
new_project() {  # $1 dir: marked git repository on main, GraphTraj set up
  rm -rf $1; mark $1
  (cd $1 && gg init -q -b main && print -r -- "$MARK" > .gitignore && gg add .gitignore && gg -c user.name=v704 -c user.email=v704@invalid commit -q -m "isolated 704 project")
  local v; v=$(print y | (cd $1 && clean $GT setup 2>&1) | tail -1); ck $? "setup ${1:t}: graphtraj setup" "${v[1,160]}"
  # Setup selects no roles; the probe's budget plans an `engineer` Session, so declare that one role. It is never
  # launched (the swarm probe is refused before any launch), so its model is a placeholder, not a real model.
  clean $PY -I - $1 <<'EOF'
import sys, yaml
from pathlib import Path
graphtraj = Path(sys.argv[1]) / '.graphtraj'
roles = graphtraj / 'roles.yml'
document = yaml.safe_load(roles.read_text()) or {}
document['roles'] = {'engineer': {'runtime': 'codex', 'model': 'probe-704-unlaunched'}}
document['role_tree'] = {'engineer': {}}
roles.write_text(yaml.safe_dump(document, sort_keys=False))
config = next(p for p in (graphtraj / 'config.yml', graphtraj / 'core' / 'config.yml') if p.is_file())
document = yaml.safe_load(config.read_text()) or {}
document.setdefault('task_graph', {})['exempt_tasks'] = ['1', '2', '3']
config.write_text(yaml.safe_dump(document, sort_keys=False))
EOF
  ck $? "setup ${1:t}: roles.yml declares the unlaunched role engineer; probe Tasks 1-3 are exempt standing Tasks"
}
bindings() {  # $1 runtimes output file: every claude binding's stale/matches_current
  clean $PY -I - $1 <<'EOF'
import json, sys, yaml
text = open(sys.argv[1]).read()
try: document = json.loads(text)
except ValueError:
    try: document = yaml.safe_load(text)
    except yaml.YAMLError: print('unparsed output: ' + text.strip()[:200]); sys.exit(1)
found = []
def walk(value, where):
    if isinstance(value, dict):
        if 'stale' in value and 'matches_current' in value: found.append((where, value['stale'], value['matches_current']))
        for key, item in value.items(): walk(item, f'{where}/{key}')
    elif isinstance(value, list):
        for i, item in enumerate(value): walk(item, f'{where}[{i}]')
walk(document, '')
print('; '.join(f'{w}: stale {s}, matches_current {m}' for w, s, m in found) or 'no binding with stale/matches_current')
sys.exit(0 if found and all(s is False and m is True for _, s, m in found) else 1)
EOF
}

case $STEP in
preflight)
  say "preflight (Main). Dialog: none. Network: one short model reply (claude -p). Creates only the marked /tmp/graphtraj-704-* projects and <Harness>/tmp/704/verify."
  print -r -- "Worktree $(print -r -- $WT | san) | knobs: ${VERIFY704_H:+H }${VERIFY704_RT:+RT }${VERIFY704_TMP:+TMP }${VERIFY704_ROOT:+ROOT }${VERIFY704_CLAUDE:+CLAUDE }${NOCLAUDE:+NO_CLAUDE }(none means Main's run)"
  [[ -n $ZSH_VERSION ]]; ck $? preflight-zsh "launched through zsh $ZSH_VERSION"
  [[ ${${TMPDIR:-/tmp}:A}/ != ${H:A}/* ]]; ck $? preflight-tmpdir "TMPDIR outside the Harness"
  v=$(clean $PY -I -c 'import importlib.metadata as m; print(m.version("graphtraj"), m.version("graftling"))' 2>&1); [[ $v == "$NEW $NEW" ]]; ck $? preflight-rt "RT graphtraj | graftling = $v (scripts/adopt-704 I done)"
  v=$(clean node --version 2>&1); ck $? preflight-node "$v"
  for d in $ROOT $P $PU $PE; do ours $d; ck $? preflight-target "$(print -r -- $d | san) $([[ -e $d ]] && print 'exists, made by this script' || print absent)"; done
  (( OK )) || { verdict preflight "" "fix the FAIL lines; nothing was created"; exit 1; }
  rm -rf $ROOT; mark $ROOT; mark $PE
  C=$(real_claude)
  if [[ -n $NOCLAUDE ]]; then skip preflight-claude-version; skip preflight-claude-probe
  else
    [[ -n $C ]]; ck $? preflight-claude-found "$(print -r -- ${C:-not on PATH} | san)"
    v=$(cd $PE && bounded 30 clean claude --version 2>&1 | head -1); [[ $v == *$WANT_CLAUDE* ]]; ck $? preflight-claude-version "$v"
    v=$(cd $PE && bounded 30 hclean claude auth status 2>&1 | clean $PY -I -c 'import json, sys
t = sys.stdin.read()
try: d = json.loads(t); print("loggedIn", d.get("loggedIn"), "authMethod", d.get("authMethod"))
except ValueError: print("not JSON:", t.strip().splitlines()[0][:100] if t.strip() else "(empty)")')
    print -r -- "FACT $TASK claude auth status: $v"
    (cd $PE && bounded 120 hclean claude -p "Reply with exactly one line: READY-704 and the model id you are running. Use no tool." < /dev/null > $ROOT/probe.txt 2>&1); r=$?
    grep -q READY-704 $ROOT/probe.txt; ck $? preflight-claude-probe "exit $r; $(grep -m1 READY-704 $ROOT/probe.txt || head -c 200 $ROOT/probe.txt | tr '\n' ' ' | san)"
  fi
  new_project $P; new_project $PU
  register $P 1 none | sed 's/^/  /'; ck $? preflight-probe-task "Task 1 without a budget, ready"
  register $P 2 budget | sed 's/^/  /'; ck $? preflight-probe-task "Task 2 with a budget, ready"
  v=$(graph_budget $P); [[ $v == "1:ready:False 2:ready:True" ]]; ck $? preflight-probe-ready "task graph: $v"
  verdict preflight "zsh $THIS cli" "report this output to the team; then: zsh $THIS cleanup" ;;

cli)
  say "cli (Main). Dialog: none. Network: none. Upgraded RT's graphtraj on <Harness> (read only) and the isolated projects."
  [[ -f $P/$MARK && -f $PU/$MARK && -f $ROOT/$MARK ]] || { print -r -- "STOP: run preflight first"; exit 1; }
  E=$ROOT/cli; mkdir -p $E
  v=$(clean $GT --version 2>&1 | tr '\n' ' '); [[ $v == *$NEW* ]]; ck $? cli-version "$v"
  # (1) claude-host --write without --claude (unless the rehearsal knob is set), then uninstall in PU.
  for d in $P $PU; do
    (cd $d && clean $GT claude-host --project $d $CLAUDEARG --write > $E/${d:t}-write.json 2> $E/${d:t}-write.err); ck $? cli-claude-host-write "${d:t}$([[ -n $CLAUDEARG ]] && print ' (knob --claude: auto-discovery NOT shown)')"
  done
  [[ -z $CLAUDEARG ]]; ck $? cli-claude-autodiscovery "no --claude given; config.json claude: $(clean $PY -I -c 'import json, sys; print(json.load(open(sys.argv[1]))["claude"])' $P/.graphtraj/claude-host/config.json 2>&1 | san)"
  [[ -f $P/.claude/skills/graphtraj/SKILL.md && -f $P/.claude/skills/graphtraj/.graphtraj-managed ]]; ck $? cli-entry-skill ".claude/skills/graphtraj/SKILL.md and .graphtraj-managed written"
  cmp -s $P/.claude/skills/graphtraj/SKILL.md $RT/share/graphtraj/skills/graphtraj/SKILL.md; ck $? cli-entry-skill-installed "equals RT's share/graphtraj/skills/graphtraj/SKILL.md"
  grep -q "on('tool.run'" $P/$HOOKREL; ck $? cli-tool-run-hook "$HOOKREL has on('tool.run'"
  grep -q '\.gitignore' $E/${P:t}-write.err && grep -q -i restart $E/${P:t}-write.err; ck $? cli-reminders ".gitignore and restart reminders on stderr"
  mkdir -p $ROOT/gemini
  (cd $PU && clean $GT uninstall --project $PU $GEM > $E/uninstall-preview.txt 2>&1); ck $? cli-uninstall-preview "read-only preview (isolated --gemini-config-dir)"
  ! grep -q '\.claude\.json' $E/uninstall-preview.txt; ck $? cli-uninstall-scope "the preview names no ~/.claude.json change"
  (cd $PU && clean $GT uninstall --project $PU $GEM --yes > $E/uninstall.txt 2>&1); ck $? cli-uninstall "graphtraj uninstall --project --yes"
  left=(); for f in .claude/skills/graphtraj-claude-host .claude/skills/graphtraj; do [[ -e $PU/$f ]] && left+=$f; done
  [[ -f $PU/.mcp.json ]] && grep -q graphtraj $PU/.mcp.json && left+=.mcp.json:graphtraj
  [[ -f $PU/.claude/settings.local.json ]] && grep -q -i graftling $PU/.claude/settings.local.json && left+=settings.local.json:GRAFTLING
  (( $#left == 0 )); ck $? cli-uninstall-clean "managed Claude host files outside .graphtraj left: ${left[*]:-none}"
  print -r -- "FACT $TASK cli-uninstall: .graphtraj/claude-host $([[ -e $PU/.graphtraj/claude-host ]] && print kept || print absent); uninstall never touches <project>/.graphtraj by design"
  # (2) runtimes: every Claude binding current.
  for d in $H $P; do
    (cd $d && clean $GT runtimes > $E/runtimes-${d:t}.txt 2>&1); r=$?
    v=$(bindings $E/runtimes-${d:t}.txt); ck $(( r || $? )) cli-runtimes "$(print -r -- ${d:t} | san): exit $r; ${v[1,400]}"
  done
  # (3) doctor: Harness, then main ahead of dev in P and back after the fast-forward.
  (cd $H && clean $GT doctor > $E/doctor-harness.txt 2>&1); ck $? cli-doctor-harness "exit 0; $(grep -c -i warn $E/doctor-harness.txt) warning line(s)"
  (cd $P && gg -c user.name=v704 -c user.email=v704@invalid commit -q --allow-empty -m 'post-setup commit on main')
  (cd $P && clean $GT doctor > $E/doctor-ahead.txt 2>&1); r=$?
  ff=$(grep -o -E 'git -C [^ ]+ merge --ff-only [^ ]+' $E/doctor-ahead.txt | head -1)
  [[ $r == 0 && -n $ff ]] && grep -q 'not in dev' $E/doctor-ahead.txt; ck $? cli-doctor-ahead "exit $r; $(grep -m1 'not in dev' $E/doctor-ahead.txt | san | cut -c1-240)"
  if [[ -n $ff ]]; then (cd $P && clean GIT_TERMINAL_PROMPT=0 ${=ff} > /dev/null 2>&1); ck $? cli-doctor-ff "ran the printed command: $(print -r -- $ff | san)"; fi
  (cd $P && clean $GT doctor > $E/doctor-after.txt 2>&1); r=$?
  [[ $r == 0 ]] && ! grep -q 'not in dev' $E/doctor-after.txt; ck $? cli-doctor-after-ff "exit $r; the warning is gone"
  # (4) budget gate: unbudgeted Task 1 refused, no Session; malformed budget refused at registration.
  v=$(graph_budget $P); [[ $v == *"1:ready:False"* && $v == *"2:ready:True"* ]]; ck $? cli-has-budget "$v"
  role=$(clean $PY -I -c 'import sys, yaml; d = yaml.safe_load(open(sys.argv[1])) or {}; print(next(iter(d.get("role_tree") or {}), ""))' $P/.graphtraj/roles.yml 2>/dev/null)
  print -r -- "  swarm role: ${role:-none in role_tree}"
  clean $PY -I -c 'import sys, yaml; yaml.safe_dump({"tasks": [{"task_id": "1", "role": sys.argv[2]}]}, open(sys.argv[1], "w"))' $E/swarm-1.yml ${role:-coding-team.engineer}
  before=$(print -l $P/.graphtraj/**/session.yml(N) | wc -l | tr -d ' ') wt0=$(gg -C $P worktree list | wc -l | tr -d ' ')
  (cd $P && bounded 60 clean $GT delivery --swarm-input $E/swarm-1.yml > $E/swarm-1.txt 2>&1); r=$?
  after=$(print -l $P/.graphtraj/**/session.yml(N) | wc -l | tr -d ' ') wt1=$(gg -C $P worktree list | wc -l | tr -d ' ')
  [[ $r != 0 ]] && grep -q 'invalid-task' $E/swarm-1.txt && grep -q -i 'execution budget' $E/swarm-1.txt; ck $? cli-swarm-refused "exit $r; $(grep -m1 -i 'budget' $E/swarm-1.txt | san | cut -c1-200)"
  [[ $before == $after && $wt0 == $wt1 ]]; ck $? cli-swarm-no-session "session.yml $before -> $after, worktrees $wt0 -> $wt1"
  v=$(register $P 3 malformed 2>&1); r=$?; [[ $r != 0 ]] && [[ $(graph_budget $P) != *"3:"* ]]; ck $? cli-malformed-budget "registration refused: ${${v//$'\n'/ }[1,240]}"
  # (5) Issue backup rendering through the installed module.
  v=$(clean $PY -I - <<'EOF'
from graphtraj.graph.github_backup import _render
body = ('---\ndifficulty: medium\ndifficulty_reason: Spans two modules\nexecution_budget:\n  estimated_minutes:\n'
        '    total: 80\n  planned_sessions:\n    engineer: 1\n  correction_rounds: 2\n  estimation_note: Includes review\n'
        '  on_exceed: Report to the parent\n---\n# Backup this task\n\nDeliver the backup.\n')
task = {'task_id': '42', 'task_name': 'backup-this-task', 'source': 'local:42', 'title': 'Backup this task', 'body': body,
        'dependencies': [], 'schema_version': 2, 'parent_id': None, 'disposition': 'active', 'replaced_by': [],
        'retirement_reason': None, 'status': 'implementing', 'active': True}
text = _render(task, 'abc', {'42': {'children': []}})['body']
head = text.split('<details>')[0]
assert any(line.startswith('|') and 'Difficulty' in line for line in head.splitlines()), head[:400]
assert '<details>' in text and '</details>' in text, 'no collapsed budget card'
lines = text.splitlines()
assert 'execution_budget:' not in text and 'difficulty_reason:' not in text, 'raw budget YAML in the document'
assert not any(line.strip() == '---' and i and lines[i - 1].strip() for i, line in enumerate(lines)), 'a --- line directly after text'
print('metadata table row Difficulty, collapsed <details> budget card, no raw YAML, no --- directly after text')
EOF
); ck $? cli-issue-backup-render "$v"
  verdict cli "zsh $THIS plugins" "report this output and $E to the team" ;;

plugins)
  say "plugins (Main). Dialog: none. Network: none. Real claude plugin validate and node --check (60 s bound each)."
  [[ -f $P/$HOOKREL ]] || { print -r -- "STOP: run cli first"; exit 1; }
  GP=$(clean $PY -I -c 'import graftling, pathlib; print(pathlib.Path(graftling.__file__).parent)')
  typeset -A DIRS; DIRS=(harness $H/.claude/skills/graphtraj-claude-host isolated $P/.claude/skills/graphtraj-claude-host
                         graftling-marketplace $GP graftling-claude-plugin $GP/claude-plugin)
  for k in harness isolated graftling-marketplace graftling-claude-plugin; do
    d=${DIRS[$k]}
    if [[ -n $NOCLAUDE ]]; then skip plugin-validate-$k
    else v=$(bounded 60 clean claude plugin validate $d 2>&1); ck $? plugin-validate-$k "$(print -r -- $d | san): ${${v//$'\n'/ | }[1,240]}"; fi
    m=($d/hooks/host_context.mjs(N)); (( $#m )) || continue
    clean node --check $m[1]; ck $? node-check-$k "$(print -r -- $m[1] | san)"
    grep -q "on('tool.run'" $m[1]; ck $? tool-run-$k "on('tool.run' present"
  done
  verdict plugins "zsh $THIS roundtrip" "report this output to the team" ;;

roundtrip)
  say "roundtrip (Main). Dialog: none. Network: none. The isolated project's written host_context.mjs in node; its tool.run starts the real RT context process (no Claude parent: it must refuse, so the call is denied); the prepare documents it sent are then consumed by RT's graphtraj.runtimes.claude.host NativeCalls."
  [[ -f $P/$HOOKREL ]] || { print -r -- "STOP: run cli first"; exit 1; }
  E=$ROOT/roundtrip; mkdir -p $E
  RP=${P:A}
  clean node --input-type=module - $RP/$HOOKREL $RP $E/prepared.json > $E/node.txt 2>&1 <<'EOF'
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {readFileSync, writeFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
const [module, project, out] = process.argv.slice(2);
const settings = JSON.parse(readFileSync(`${project}/.claude/settings.local.json`, 'utf8')).env;
const {register} = await import(pathToFileURL(module).href);
const handlers = new Map();
register((name, matcher, fn) => { handlers.set(fn && matcher.tool ? `${name}:${matcher.tool}` : name, fn ?? matcher); return {catch() {}}; });
const session = '7f0c2a3e-7040-4d70-9704-000000000704', sent = [], argvs = [];
const $ = {
  session: {id: async () => session, cwd: async () => project},
  env: {get: async key => key === 'OS' ? 'Darwin' : settings[key]},
  process: {run: async (argv, options) => {
    argvs.push(argv); sent.push(JSON.parse(options.stdin));
    const done = spawnSync(argv[0], argv.slice(1), {input: options.stdin, encoding: 'utf8', timeout: 30000});
    return {exitCode: done.status ?? 1, stdout: done.stdout ?? '', stderr: done.stderr ?? String(done.error)};
  }},
  command: {register: async () => {}}, tool: {list: async () => []}, clock: {setTimeout: () => {}}, ui: {log: () => {}},
};
const calls = [
  ['tasks', {action: 'execute', feature: 'task_register', arguments_file: `${project}/.graphtraj/probe-704/register 704 multi word.yml`}],
  ['subagents', {action: 'execute', feature: 'send', arguments: {agent: 'engineer@704', message: 'hello child, several words\nsecond line'}}],
];
for (const [tool, input] of calls) {
  let forwarded = false;
  const result = await handlers.get(`tool.run:mcp__graphtraj__${tool}`)($, {tool: `mcp__graphtraj__${tool}`, tool_use_id: 'toolu_704', ...input}, async () => { forwarded = true; return 'sent'; });
  assert.deepEqual(argvs.at(-1), [settings.GRAFTLING_CLAUDE_HOST_PYTHON, '-m', 'graftling.claude.host', 'context', '--config', settings.GRAFTLING_CLAUDE_HOST_CONFIG]);
  assert.deepEqual(sent.at(-1), {operation: 'prepare', tool, session, cwd: project, agent: null, request: input});
  assert.equal(forwarded, false, 'a refused association must not forward the call');
  assert.equal(typeof result.deny, 'string');
  console.log(`tool.run ${tool}: prepare sent (envelope removed, arguments kept); real host refused outside Claude: ${result.deny.split('\n').find(Boolean).slice(0, 200)}`);
}
writeFileSync(out, JSON.stringify(sent));
EOF
  r=$?; san < $E/node.txt | sed 's/^/  node: /'; ck $r roundtrip-node "written hook: tool.run sends prepare with arguments_file and the multi-word message through the real RT process, and fails closed"
  clean $PY -I - $E/prepared.json $RP > $E/python.txt 2>&1 <<'EOF'
import json, sys
from pathlib import Path
from graftling import AgentsError, AgentsResult
from graphtraj.runtimes.claude.host import NativeCalls
prepared, project = json.load(open(sys.argv[1])), Path(sys.argv[2])
served = []
def bind(session, cwd):
    def call(tool, request):
        served.append((tool, session, request)); return AgentsResult({'session': session, 'tool': tool})
    return call
host = NativeCalls(bind, project)
for document in prepared:
    request, tool = document['request'], document['tool']
    host.context(document)
    try:
        host.call({**request, 'arguments': {**request.get('arguments', {}), 'message': 'hello child, other words'}} if tool == 'subagents' else {**request, 'arguments_file': request['arguments_file'] + 'x'}, tool)
        raise SystemExit(f'{tool}: a call differing in one argument was served')
    except AgentsError as error:
        assert 'No matching' in str(error), error
    assert host.call(request, tool).document == {'session': document['session'], 'tool': tool}
    try:
        host.call(request, tool); raise SystemExit(f'{tool}: one association served twice')
    except AgentsError as error:
        assert 'No matching' in str(error), error
    print(f'{tool}: the exact request is served once for its Session; a one-argument difference and a replay are refused')
assert len(served) == len(prepared) == 2
EOF
  r=$?; san < $E/python.txt | sed 's/^/  python: /'; ck $r roundtrip-host "RT graphtraj.runtimes.claude.host consumes node's prepare documents (arguments_file and multi-word input)"
  verdict roundtrip "zsh $THIS live" "report this output to the team" ;;

live)
  say "live (Main). Dialog: none expected (claude -p; nothing is answered or edited). Network: model turns. Bound: 240 s. Real Claude Code $WANT_CLAUDE in ${P:t} with the project's .mcp.json given explicitly (--mcp-config, --strict-mcp-config) and only mcp__graphtraj__tasks allowed; the generated plugin loaded for this session with --plugin-dir and its env with --settings (no trust change)."
  [[ -f $P/$HOOKREL ]] || { print -r -- "STOP: run cli first"; exit 1; }
  E=$ROOT/live; mkdir -p $E
  if [[ -n $NOCLAUDE ]]; then skip live-claude; verdict live "zsh $THIS cleanup" "report this output to the team"; exit; fi
  ASK='Call the MCP tool mcp__graphtraj__tasks exactly once with {"action": "execute", "feature": "task_graph", "arguments": {}}. Then reply with exactly one line: DONE-704 followed by the number of tasks in its result. Use no other tool.'
  # The prompt goes directly after -p: --mcp-config and --allowedTools take several values, so each is followed by
  # another option. --plugin-dir loads the generated plugin for this session only (Claude Code skips project-scope
  # plugins in an untrusted folder); --settings supplies the hook's env. No trust store or permission mode changes.
  (cd $P && bounded 240 hclean claude -p "$ASK" --output-format stream-json --verbose \
      --plugin-dir $P/.claude/skills/graphtraj-claude-host --settings $P/.claude/settings.local.json \
      --mcp-config $P/.mcp.json --allowedTools mcp__graphtraj__tasks --strict-mcp-config < /dev/null > $E/stream.jsonl 2> $E/stderr.txt); r=$?
  clean $PY -I - $E/stream.jsonl $r > $E/judge.txt 2>&1 <<'EOF'
import json, sys
events = []
for line in open(sys.argv[1]):
    try: events.append(json.loads(line))
    except ValueError: pass
init = next((e for e in events if e.get('type') == 'system' and e.get('subtype') == 'init'), {})
servers = {s.get('name'): s.get('status') for s in init.get('mcp_servers') or []}
print(f'FACT 704 live: exit {sys.argv[2]}; claude_code_version {init.get("claude_code_version")}; mcp servers {servers}; '
      f'tasks tool listed {"mcp__graphtraj__tasks" in (init.get("tools") or [])}; plugins {[p.get("name") for p in init.get("plugins") or []]}')
loaded = [str(p.get('name', '')) for p in init.get('plugins') or []]
ours = any(name.split('@')[0] == 'graphtraj-claude-host' for name in loaded)
warnings = [f'{w.get("type")}: {str(w.get("message", ""))[:240]}' for w in init.get('plugin_warnings') or []]
print(f'FACT 704 live: loaded plugins {loaded}; graphtraj-claude-host loaded: {ours}')
print(f'FACT 704 live: plugin_warnings {warnings or "none"}')
uses = [b for e in events if e.get('type') == 'assistant' for b in e.get('message', {}).get('content') or [] if b.get('type') == 'tool_use']
results = {b.get('tool_use_id'): b for e in events if e.get('type') == 'user'
           for b in e.get('message', {}).get('content') or [] if b.get('type') == 'tool_result'}
text = lambda b: b['content'] if isinstance(b.get('content'), str) else ' '.join(c.get('text', '') for c in b.get('content') or [])
final = next((e.get('result') for e in events if e.get('type') == 'result'), '') or ''
print(f'FACT 704 live: tool calls {[u.get("name") for u in uses]}; final line has DONE-704: {"DONE-704" in final}')
# Only the results of mcp__graphtraj__tasks calls are judged (paired by tool_use id).
tasks = [results[u['id']] for u in uses if u.get('name') == 'mcp__graphtraj__tasks' and u.get('id') in results]
for b in tasks: print(f'FACT 704 live tasks tool_result (is_error {b.get("is_error")}): {text(b)[:300]!r}')
if not init:  # no system/init event: a launch or argument error, never a boundary
    print('RESULT-704 live: FAIL (Claude Code did not start a session; see stderr)'); sys.exit(3)
served = [b for b in tasks if not b.get('is_error') and 'No matching' not in text(b) and ('"tasks"' in text(b) or 'tasks:' in text(b))]
refused = [b for b in tasks if 'No matching' in text(b)]
if served:
    print('RESULT-704 live: ROUNDTRIP (tool.run prepared the call; the host served it to this Session)'); sys.exit(0)
if refused and ours:
    print('RESULT-704 live: FAIL (graphtraj-claude-host was loaded, yet the host refused the call as unprepared: association defect)'); sys.exit(1)
if refused:
    print('RESULT-704 live: BOUNDARY (Claude Code did not load graphtraj-claude-host in this session, see plugin_warnings; '
          'the host correctly failed closed with No matching and did not execute the call)'); sys.exit(2)
print('RESULT-704 live: BOUNDARY (no served or refused tasks call; see the FACT lines for where Claude Code stopped)'); sys.exit(2)
EOF
  r=$?; san < $E/judge.txt; print -r -- "  stderr (first lines):"; head -5 $E/stderr.txt | san | sed 's/^/    /'
  (( r != 3 )); ck $? live-session-started "Claude Code emitted its system/init event"
  (( r != 1 )); ck $? live-no-association-defect "no 'No matching' refusal while graphtraj-claude-host was loaded (judge exit $r)"
  [[ $r == 0 ]] && print -r -- "FACT $TASK live: real Claude Code round trip observed"
  [[ $r == 2 ]] && print -r -- "FACT $TASK live: boundary recorded (not a product FAIL); report it with $(print -r -- $E | san)"
  verdict live "zsh $THIS cleanup" "report this output and $E to the team" ;;

cleanup)
  say "cleanup (Main). Dialog: none. Removes the marked /tmp/graphtraj-704-* projects, <Harness>/tmp/704/verify and the rest of <Harness>/tmp/704 except backup/."
  for d in $P $PU; do [[ -f $d/$MARK ]] || continue; unset_project $d; ck $? cleanup-uninstall "graphtraj uninstall --project $(print -r -- $d | san) --yes (GraphTraj's own residue of the isolated project)"; done
  for d in $P $PU $PE $ROOT; do if [[ -f $d/$MARK ]]; then rm -rf $d; ck $? cleanup "$(print -r -- $d | san) removed"; else print -r -- "  $(print -r -- $d | san): no mark or absent, left alone"; fi; done
  for d in $TMPP/graphtraj-704-*(N/); do print -r -- "  $d: still present (no verify-704 mark), left alone"; done
  S=${ROOT:h}
  if [[ $S == */tmp/704 && -d $S ]]; then
    for d in $S/*(N) $S/.*(N); do [[ ${d:t} == backup ]] && continue; rm -rf $d; ck $? cleanup "$(print -r -- $d | san) removed"; done
    left=($S/*(N) $S/.*(N)); [[ ${(j: :)${left:t}} == (backup|) ]]; ck $? cleanup-kept "<Harness>/tmp/704 holds: ${${left:t}:-nothing}"
  fi
  verdict cleanup "zsh $WT/scripts/adopt-704/steps.zsh C    (after acceptance; rollback stays available: zsh ${ROOT:h}/backup/tools/steps.zsh R)" "report this output to the team" ;;

*) print -r -- "usage: zsh $THIS preflight|cli|plugins|roundtrip|live|cleanup"; exit 2 ;;
esac
