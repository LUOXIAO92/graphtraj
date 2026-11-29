#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 659 Main-run steps: prepare, and afterwards judge, the real acceptance of Google Antigravity's two hosts in the
# user's OWN interactive `agy` CLI session: graftling's independent host (graftling GNEW = 657's host on dev GBASE plus
# 659's three fixes: GPREV for agy's toolSummary, GR2 serving only the agy session's first conversation, and GNEW
# binding that conversation at its first prompted PreToolUse too (SessionStart may run before the host listens), from
# graftling-659.bundle next to this file) and
# GraphTraj's Main host (GraphTraj TCOMMIT, Task 658). The user's session itself is in README.md ("The user's
# session"); setup prints it with the real paths.
# RED LINE (spec D1.3): nothing here starts Antigravity or a session of it. No step runs `agy` or any subcommand of
# it (not even --version or --help), nor -p/--print/--prompt/-i, `agy acp`, stream-json, remote-agent,
# remote-control, agentapi, ConversationService or the google-antigravity SDK. preflight only LOOKS UP `agy` and
# `claude` on PATH (zsh `whence -p`) without executing them. No step starts Claude Code either.
# Run one step at a time:  zsh <this file> <STEP>     order: preflight -> setup <model> -> (user) -> judge -> cleanup
#   preflight      Read only. zsh; TMPDIR outside the Harness; graftling GBASE and GraphTraj TCOMMIT present; the
#                  bundle's sha256, verification against <Harness>/graftling and head GNEW; no host live in the
#                  projects; the Python that builds
#                  the wheels and creates the venv (setuptools >= 77, venv); agy and claude on PATH (lookup only);
#                  the venv root and the two projects absent or made by this script; no ancestor directory of the
#                  projects holds .agents, AGENTS.md, GEMINI.md, .git or .graphtraj. Network: none. Dialog: none.
#   setup <model>  <model>: the exact Claude model id GraphTraj accepts for a role without a Runtime connection
#                  (GraphTraj's Claude Adapter refuses any other: src/graphtraj/runtimes/claude/adapter.py,
#                  check_role_settings). Main asks the user before running setup; no committed file names a model.
#                  graftling's project uses no model setting (Claude Code's own default). Builds the two wheels
#                  from `git archive` of GNEW (the bundle fetched into a scratch bare clone under the venv root;
#                  <Harness>/graftling's refs are never written) and TCOMMIT (offline, --no-build-isolation),
#                  creates the venv,
#                  installs them with their dependencies (Network: PyPI), checks each installed package is
#                  identical to its commit's source; creates both projects (a re-run over this script's marked
#                  projects and venv first removes them, so judge sees only the new session; no host may be live);
#                  GraphTraj's gets .graphtraj/roles.yml
#                  (one role `claude`, worktree_access read; the README's documented path) checked by
#                  `graphtraj doctor`; runs each host's public `configuration --write`; adds the diagnostic hook
#                  group capture-659 (capture659.py; tool events with exactly the product group's matchers) and re-runs `configuration --write` to show it is kept; prints
#                  the user's session. Login: none. Dialog: none. ~1 min.
#   judge          After the user's sessions (agy exited). Reads only product records and what setup arranged
#                  (host.log, Agent records, GraphTraj's Main continuity and inbox, capture-659's records, the
#                  session file the user saved), copies them to evidence/live/<g|t>/ and prints FACT and CHECK
#                  lines and the VERDICT. Network: none. Dialog: none.
#   cleanup        After judge copied its evidence and no host is live: removes only the venv root and the two
#                  projects, each only when it carries this script's mark. Network: none. Dialog: none.
# VERDICT (judge) PASS only when, for both projects: the host's channel is gone (the session ended) and every CHECK
# of judge659.py passes: 1 the host tools were called by the top-level conversation and served; 2 two Claude
# children of it without an explicit key or endpoint, wait returned the first one's end, the second one's end was
# delivered as main_notices without wait or status; 3 create runtime=antigravity refused (unsupported-runtime in
# the session file, a failed create in host.log, no Agent record); 4 a native subagent's host-tool call made no
# Agent and (GraphTraj) no Main claim, Main continuity names the top-level conversation.
# Credentials: every started process gets an ALLOWLIST environment (clean(): HOME USER PATH TERM TMPDIR LANG);
# cred_guard STOPs if a credential- or provider-like name is in it (names only; GEMINI_, GOOGLE_ and ANTIGRAVITY_
# included). No step reads or writes a credential or the user's Antigravity or Claude settings.
# Evidence: scripts/verify-659/evidence/ (git-ignored by scripts/verify-659/.gitignore); no tracked file changes. A
# re-run of setup or judge renames an earlier run's evidence (<name>.before-<time>); nothing removes or overwrites it.
# Rehearsal knobs (Engineer only; Main leaves them unset): V659_G (graftling repository), V659_ROOT (venv root),
# V659_PG, V659_PT (the projects), V659_EVIDENCE (evidence root), V659_DEPS (a directory holding the dependencies,
# used offline through a .pth file instead of PyPI), V659_GRAFTLING=base|prev|r2 (install GBASE, which
# the first real session ran, GPREV, which serves a native subagent, or GR2, which the second real session ran and
# which needs SessionStart to reach the host, instead of the bundle's GNEW).
# No zsh special parameter name is used as a variable (path is used only as zsh's PATH array).
emulate -L zsh
setopt pipe_fail no_unset extended_glob
TASK=659
THIS=${0:A}
SD=${0:A:h}
WT=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel 2>/dev/null)
H=${WT:h:h:h:h}                                     # the Harness holds this Worktree at .graphtraj/core/worktrees/<name>
STEP=${1:-}
ARGS=("${(@)argv[2,-1]}")
path=($HOME/.local/bin /opt/homebrew/bin /usr/local/bin $path)   # where the user's agy and claude usually are
CONDA=$HOME/miniconda3/bin/python3.13               # builds the wheels and creates the venv; runs the helper with -I
[[ -x $CONDA ]] || CONDA=/usr/bin/python3
G=${V659_G:-$H/graftling}
GBASE=5bdcd37a3f5aa65caa691ebea27af26593dc4a0a      # graftling dev: 657's Antigravity host
GPREV=eead6ddcc6aba5f175407305a54e2320929e0aeb      # 659's first fix (agy's toolSummary), parent GBASE
GR2=75f2b6daf7a2bf22e4e8d828c278c7f5da52fc7b        # 659's second fix (one served conversation), parent GPREV
GNEW=ebf20b4e02ebc9507e0bd6abcee172a83e36abe6       # 659's third fix (a prompted PreToolUse binds too), parent GR2; BUNDLE's head
GBRANCH=agent/659-antigravity-host-real-acceptance
BUNDLE=$SD/graftling-659.bundle
BSHA=09c97ffce89c33173851367e81083f87dc343e87227790ae0ab28e5d7733128e
GCOMMIT=$GNEW                                       # what setup installs
[[ ${V659_GRAFTLING:-} == base ]] && GCOMMIT=$GBASE # rehearsal only: the graftling the first real session ran
[[ ${V659_GRAFTLING:-} == prev ]] && GCOMMIT=$GPREV # rehearsal only: toolSummary fixed, native subagent served
[[ ${V659_GRAFTLING:-} == r2 ]] && GCOMMIT=$GR2     # rehearsal only: binds only at SessionStart (the second real run)
TCOMMIT=656cd373d8bfaa0083397be844718a4bc54131c5    # GraphTraj dev: 658's Antigravity Main host (657 at f33d8ba3)
ROOT=${V659_ROOT:-$H/tmp/659}
VENV=$ROOT/venv
PY=$VENV/bin/python
PG=${V659_PG:-/tmp/graftling-659}
PT=${V659_PT:-/tmp/graphtraj-659}
DEPS=${V659_DEPS:-}
EV=${V659_EVIDENCE:-$SD/evidence}/live
MARK=.made-by-verify-659
HELPER=$SD/judge659.py
CAPTURE=$SD/capture659.py
GCHANNEL=$PG/.agents-control/live/channel.json
TCHANNEL=$PT/.graphtraj/antigravity-host/live/channel.json

next() { print -- "\n==> next (paste as is): $*"; }
keep_aside() {  # an earlier run's evidence is renamed, never removed or overwritten
  [[ -e $1 ]] || return 0
  local aside=$1.before-$(date +%Y%m%dT%H%M%S)
  mv $1 $aside && print -r -- "evidence of an earlier run kept as $aside"
}
say()  { print -- "\n### $*"; }
clean() {
  env -i HOME=$HOME USER=${USER:-} PATH=${(j.:.)path} TERM=${TERM:-xterm} TMPDIR=${TMPDIR:-/tmp} LANG=${LANG:-en_US.UTF-8} "$@"
}
cred_guard() {
  local names; names=$(clean env | cut -d= -f1 | grep -E '(KEY|TOKEN|SECRETS?|PASSWORD|CREDENTIALS?)$|_AUTH|_BASE_URL$|^(ANTHROPIC_|OPENAI_|DEEPSEEK_|CODEX_|CLAUDE_CODE_USE_|GEMINI_|GOOGLE_|ANTIGRAVITY_|GRAFTLING_|GRAPHTRAJ_|PIP_|UV_)' | tr '\n' ' ')
  [[ -z $names ]] || { print -r -- "STOP: credential-like names in the clean environment: $names"; exit 97; }
}
gg() { clean GIT_TERMINAL_PROMPT=0 git "$@"; }
ck() { [[ $1 == 0 ]] && print -r -- "CHECK $TASK $2: PASS${3:+ ($3)}" || print -r -- "CHECK $TASK $2: FAIL${3:+ ($3)}"; }
helper() { clean $CONDA -I $HELPER "$@"; }
check_tmp() { [[ ${${TMPDIR:-/tmp}:A} != ${H:A}(|/*) ]]; }
ours() { [[ ! -e $1 || -f $1/$MARK ]]; }       # absent, or made by this script
mark() { mkdir -p $1 && print -r -- "made by scripts/verify-659/steps.zsh setup at $(date '+%Y-%m-%dT%H:%M:%S%z')" > $1/$MARK; }
stray() {  # instruction or plugin files in an ancestor directory of $1 (lookup only)
  local d=${1:A:h} found=() n
  while :; do
    for n in .agents AGENTS.md GEMINI.md .git .graphtraj; do [[ -e $d/$n ]] && found+=$d/$n; done
    [[ $d == / ]] && break; d=${d:h}
  done
  print -r -- "${found[*]:-}"
}

# ---- preflight: read only; returns the number of failed checks ----
preflight() {
  local fails=0 r v found
  say "659 preflight (read only)"
  print -r -- "Worktree: $WT | Harness: $H | knobs: ${V659_G:+V659_G }${V659_ROOT:+V659_ROOT }${V659_PG:+V659_PG }${V659_PT:+V659_PT }${V659_EVIDENCE:+V659_EVIDENCE }${V659_DEPS:+V659_DEPS }(none means Main's run)"
  [[ -n $ZSH_VERSION ]]; r=$?; ck $r preflight-zsh "zsh $ZSH_VERSION"; (( fails += r ))
  check_tmp; r=$?; ck $r preflight-tmpdir "TMPDIR ${TMPDIR:-/tmp} outside the Harness"; (( fails += r ))
  cred_guard
  [[ $(gg -C $G cat-file -t $GBASE 2>/dev/null) == commit ]]; r=$?
  ck $r preflight-graftling "graftling base $GBASE in $G: $(gg -C $G log -1 --format=%s $GBASE 2>/dev/null)"; (( fails += r ))
  v=$(shasum -a 256 $BUNDLE 2>/dev/null | cut -d' ' -f1)
  [[ $v == $BSHA ]] && gg -C $G bundle verify -q $BUNDLE >/dev/null 2>&1 \
    && [[ $(gg bundle list-heads $BUNDLE 2>/dev/null) == "$GNEW refs/heads/$GBRANCH" ]]; r=$?
  ck $r preflight-bundle "${BUNDLE:t} sha256 $v (expected $BSHA), verifies against $G (needs $GBASE), head $GNEW $GBRANCH"; (( fails += r ))
  [[ $GCOMMIT == $GNEW ]] || print -r -- "  REHEARSAL: V659_GRAFTLING=${V659_GRAFTLING:-}, setup installs graftling $GCOMMIT instead of the bundle's $GNEW"
  [[ $(gg -C $WT cat-file -t $TCOMMIT 2>/dev/null) == commit ]]; r=$?
  ck $r preflight-graphtraj "GraphTraj $TCOMMIT: $(gg -C $WT log -1 --format=%s $TCOMMIT 2>/dev/null | cut -c1-90)"; (( fails += r ))
  print -r -- "  (this Worktree's HEAD $(gg -C $WT rev-parse --short HEAD); src/ and pyproject.toml changed since $TCOMMIT: $(gg -C $WT diff --name-only $TCOMMIT HEAD -- src pyproject.toml | wc -l | tr -d ' ') files; setup installs $TCOMMIT itself)"
  v=$(clean $CONDA -I -c 'import sys, setuptools, venv; print(sys.version.split()[0], setuptools.__version__)' 2>&1)
  clean $CONDA -I -c 'import sys, setuptools; sys.exit(not (sys.version_info >= (3, 12) and int(setuptools.__version__.split(".")[0]) >= 77))' 2>/dev/null
  r=$?; ck $r preflight-python "$CONDA: Python and setuptools $v"; (( fails += r ))
  print -r -- "  agy on PATH (lookup only, not executed): $(whence -p agy || print -r -- 'not found')"
  print -r -- "  claude on PATH (lookup only, not executed): $(whence -p claude || print -r -- 'not found'); $HOME/.local/bin/claude: $([[ -x $HOME/.local/bin/claude ]] && print present || print absent)"
  for v in $ROOT $PG $PT; do
    ours $v; r=$?; ck $r preflight-target "$v $([[ -e $v ]] && print 'exists, made by this script' || print absent)"; (( fails += r ))
  done
  for v in $PG $PT; do
    found=$(stray $v); [[ -z $found ]]; r=$?; ck $r preflight-isolated "${v}: ancestors hold ${found:-none of .agents AGENTS.md GEMINI.md .git .graphtraj}"; (( fails += r ))
  done
  for v in $GCHANNEL $TCHANNEL; do   # setup resets the projects: no agy session may be serving one
    [[ ! -e $v ]]; r=$?; ck $r preflight-no-live-host "$v $([[ -e $v ]] && print 'LIVE: end the agy session first' || print absent)"; (( fails += r ))
  done
  return $fails
}

# ---- the user's session, from README.md, with this run's paths ----
user_steps() {
  local text; text=$(sed -n '/^<!-- user-steps -->$/,/^<!-- \/user-steps -->$/p' $SD/README.md | sed -e '1d' -e '$d')
  text=${text//\/tmp\/graftling-659/$PG}; text=${text//\/tmp\/graphtraj-659/$PT}
  print -r -- $text
}

case $STEP in
preflight)
  preflight; fails=$?
  print -r -- ''; print -r -- "NOTE setup needs <model>: the exact Claude model id GraphTraj accepts for a role without a Runtime connection (src/graphtraj/runtimes/claude/adapter.py, check_role_settings). Ask the user first; graftling's project uses Claude Code's own default."
  if (( fails == 0 )); then print -r -- ''; print -r -- "VERDICT 659 preflight: PASS"; next "zsh $THIS setup <model the user agreed>"
  else print -r -- ''; print -r -- "VERDICT 659 preflight: FAIL ($fails checks failed; nothing was changed)"; fi
  ;;
setup)
  MODEL=${ARGS[1]:-}
  [[ $MODEL == [A-Za-z0-9._:-]## ]] || { print -r -- "STOP: setup needs one argument: the Claude model id the user agreed (see preflight's NOTE)"; print -r -- ''; print -r -- "VERDICT 659 setup: FAIL (no model given; nothing was changed)"; exit 2; }
  preflight || { print -r -- ''; print -r -- "VERDICT 659 setup: FAIL (preflight failed; nothing was changed)"; exit 1; }
  fails=0
  mkdir -p $EV; keep_aside $EV/setup-facts.txt; : > $EV/setup-facts.txt
  say "candidates: wheels from git archive of $GCOMMIT and $TCOMMIT, venv $VENV"
  mark $ROOT; rm -rf $ROOT/graftling.git $ROOT/src-graftling $ROOT/src-graphtraj $ROOT/wheels $VENV; mkdir -p $ROOT/src-graftling $ROOT/src-graphtraj $ROOT/wheels
  # The bundle is fetched into a scratch bare clone that borrows $G's objects; $G's refs are never written.
  gg clone -q --bare --shared --template= $G $ROOT/graftling.git \
    && gg -C $ROOT/graftling.git fetch -q $BUNDLE "refs/heads/${GBRANCH}:refs/heads/${GBRANCH}"; r=$?
  [[ $r == 0 && $(gg -C $ROOT/graftling.git rev-parse "refs/heads/$GBRANCH" 2>/dev/null) == $GNEW \
     && $(gg -C $ROOT/graftling.git rev-list "$GBASE..$GNEW" 2>/dev/null | tr '\n' ' ') == "$GNEW $GR2 $GPREV " ]]; r=$?
  ck $r setup-bundle "bundle fetched into $ROOT/graftling.git: $GBRANCH = $GNEW; $GBASE..$GNEW is exactly $GPREV, $GR2, $GNEW"; (( fails += r ))
  gg -C $ROOT/graftling.git archive $GCOMMIT | tar -x -C $ROOT/src-graftling && gg -C $WT archive $TCOMMIT | tar -x -C $ROOT/src-graphtraj; r=$?
  ck $r setup-sources "git archive of graftling $GCOMMIT and GraphTraj $TCOMMIT into $ROOT"; (( fails += r ))
  for v in $ROOT/src-graftling $ROOT/src-graphtraj; do
    (cd $ROOT && clean $CONDA -m pip wheel --no-deps --no-build-isolation --disable-pip-version-check --no-cache-dir -q -w $ROOT/wheels $v) 2>&1 | grep -v 'Caches/pip' | tail -5
  done
  wheels=($ROOT/wheels/graftling-*.whl(N) $ROOT/wheels/graphtraj-*.whl(N))
  names=(${wheels:t})
  (( ${#wheels} == 2 )); r=$?; ck $r setup-wheels "$names"; (( fails += r ))
  for v in $wheels; do print -r -- "wheel ${v:t} sha256 $(shasum -a 256 $v | cut -d' ' -f1)" | tee -a $EV/setup-facts.txt; done
  clean $CONDA -m venv $VENV; r=$?; ck $r setup-venv "$CONDA -m venv $VENV"; (( fails += r ))
  if [[ -n $DEPS ]]; then   # rehearsal: dependencies from a local directory, no index
    clean $PY -m pip install -q --disable-pip-version-check --no-cache-dir --no-deps --no-index $wheels 2>&1 | grep -v 'Caches/pip'
    print -r -- $DEPS > $(clean $PY -I -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')/zz-verify-659-deps.pth
  else
    clean $PY -m pip install -q --disable-pip-version-check --no-cache-dir $wheels 2>&1 | grep -v 'Caches/pip'
  fi
  site=$(clean $PY -I -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
  v=$(cd $ROOT && clean $PY -I -c 'import graftling, graphtraj, graftling.antigravity.host, graphtraj.runtimes.antigravity.host, yaml, websockets, click; print(graftling.__version__, graftling.__file__, graphtraj.__file__)' 2>&1)
  [[ $v == *$site/graftling/*$site/graphtraj/* ]]; r=$?; ck $r setup-import "$v"; (( fails += r ))
  diff -rq -x __pycache__ $ROOT/src-graftling/src/graftling $site/graftling > $ROOT/diff-graftling.txt 2>&1; r=$?
  ck $r setup-installed-graftling "installed graftling/ vs $GCOMMIT src/graftling: $(wc -l < $ROOT/diff-graftling.txt | tr -d ' ') differences"; (( fails += r ))
  diff -rq -x __pycache__ $ROOT/src-graphtraj/src/graphtraj $site/graphtraj > $ROOT/diff-graphtraj.txt 2>&1; r=$?
  ck $r setup-installed-graphtraj "installed graphtraj/ vs $TCOMMIT src/graphtraj: $(wc -l < $ROOT/diff-graphtraj.txt | tr -d ' ') differences"; (( fails += r ))
  clean $PY -m pip list --disable-pip-version-check 2>/dev/null | tee -a $EV/setup-facts.txt | grep -iE '^(graftling|graphtraj|pyyaml|websockets|click) '

  # A re-run starts both projects afresh (records, capture, session file), so judge sees only the new session.
  # They carry this script's mark (preflight) and no host is live in them (preflight).
  for v in $PG $PT; do
    if [[ -e $v ]]; then rm -rf $v; [[ ! -e $v ]]; r=$?; ck $r setup-reset "$v from an earlier setup removed (records, capture, session file)"; (( fails += r )); fi
  done

  say "graftling's independent host project $PG"
  mark $PG
  (cd $PG && clean $PY -m graftling.antigravity.host configuration --project $PG --write) > $ROOT/conf-g.txt 2>&1; r=$?
  ck $r setup-g-configuration "configuration --write: $(tr -d '\n ' < $ROOT/conf-g.txt | cut -c1-300)"; (( fails += r ))

  say "GraphTraj Main host project $PT"
  mark $PT; mkdir -p $PT/.graphtraj
  print -r -- "roles:
  claude:
    runtime: claude
    model: $MODEL
    worktree_access: read
role_tree:
  claude: {}" > $PT/.graphtraj/roles.yml
  v=$(cd $PT && clean $VENV/bin/graphtraj doctor 2>&1); [[ $v == *'roles: OK'* ]]; r=$?
  ck $r setup-t-roles "graphtraj doctor in $PT: ${v//$'\n'/ | }"; (( fails += r ))
  (cd $PT && clean $PY -m graphtraj.runtimes.antigravity.host configuration --project $PT --write) > $ROOT/conf-t.txt 2>&1; r=$?
  ck $r setup-t-configuration "configuration --write: $(tr -d '\n ' < $ROOT/conf-t.txt | cut -c1-300)"; (( fails += r ))

  say "capture-659 hook group in each project, kept by a re-run of configuration --write"
  for v in g t; do
    if [[ $v == g ]]; then proj=$PG plug=graftling channel=$GCHANNEL mod=graftling.antigravity.host
    else proj=$PT plug=graphtraj channel=$TCHANNEL mod=graphtraj.runtimes.antigravity.host; fi
    hooks=$proj/.agents/plugins/$plug/hooks.json
    mkdir -p $proj/.capture-659 && cp $CAPTURE $proj/.capture-659/capture659.py
    helper add-capture $hooks $PY $proj/.capture-659/capture659.py $proj/.capture-659/hooks.jsonl $channel
    before=$(helper groups $hooks)
    (cd $proj && clean $PY -m $mod configuration --project $proj --write) > /dev/null 2>&1
    after=$(helper groups $hooks)
    [[ $before == $after && $after == *"$plug "* && $after == *'capture-659 '* ]]; r=$?
    ck $r setup-$v-capture-kept "hook groups before and after the re-run: ${after//$'\n'/ ; }"; (( fails += r ))
    # capture-659 matches exactly the tool names the product hook answers for (spec D4.2: it never answers for another tool)
    out=$(helper same-matchers $hooks); r=$?; ck $r setup-$v-capture-matcher "$out"; (( fails += r ))
    # the capture hook answers as the product hook does for its own tool and exits 0 (stand-in event; record removed)
    out=$(print -r -- "{\"conversationId\":\"setup-self-test\",\"toolCall\":{\"name\":\"mcp_${plug}_${plug}_subagents\",\"args\":{\"action\":\"discover\"}}}" | (cd $proj/.agents/plugins/$plug && clean $PY -I $proj/.capture-659/capture659.py PreToolUse $ROOT/capture-self-test.jsonl $channel)); r=$?
    [[ $r == 0 && $out == '{"decision": "allow"}' ]]; r=$?; ck $r setup-$v-capture-neutral "capture hook output for a host-tool PreToolUse: $out"; (( fails += r ))
    rm -f $ROOT/capture-self-test.jsonl
    print -r -- "$v: $(cd $proj && find . -type f | grep -v '/__pycache__/' | sort | tr '\n' ' ')" | tee -a $EV/setup-facts.txt
  done
  if (( fails == 0 )); then
    say "THE USER'S SESSION (also README.md 'The user's session')"
    user_steps
    print -r -- ''; print -r -- "VERDICT 659 setup: PASS (both projects ready; the user's session above is next)"
    next "after the user's two sessions: zsh $THIS judge"
  else
    print -r -- ''; print -r -- "VERDICT 659 setup: FAIL ($fails checks failed; do not start the user's session)"
  fi
  ;;
judge)
  cred_guard
  fails=0; mkdir -p $EV
  for v in g t; do
    if [[ $v == g ]]; then proj=$PG plug=graftling channel=$GCHANNEL tools=(subagents)
    else proj=$PT plug=graphtraj channel=$TCHANNEL tools=(subagents tasks); fi
    say "judge $v: $proj"
    keep_aside $EV/$v; mkdir -p $EV/$v
    [[ -d $proj && ! -e $channel ]]; r=$?
    ck $r ${v}0-ended "project present, host channel gone (the session ended): $([[ -e $channel ]] && print 'channel LIVE' || print gone)"; (( fails += r ))
    helper judge $v $plug $plug $proj $proj/659-session.txt $EV/$v $tools 2>&1 | tee $EV/$v/judgement.txt
    grep -q "^RESULT $v PASS$" $EV/$v/judgement.txt || (( fails += 1 ))
  done
  print -r -- ''; print -r -- "evidence: $EV/{g,t}/ ($(find $EV -type f | wc -l | tr -d ' ') files)"
  if (( fails == 0 )); then print -r -- ''; print -r -- "VERDICT 659 judge: PASS (both hosts, criteria 1-4)"
  else print -r -- ''; print -r -- "VERDICT 659 judge: FAIL ($fails project results or session ends failed; see the CHECK and FACT lines)"; fi
  next "zsh $THIS cleanup"
  ;;
cleanup)
  fails=0
  for v in g t; do [[ -s $EV/$v/judgement.txt ]] || { print -r -- "STOP: judge has not copied the evidence of $v ($EV/$v/judgement.txt)"; fails=1; }; done
  for v in $GCHANNEL $TCHANNEL; do [[ -e $v ]] && { print -r -- "STOP: a host is still live ($v): end the agy session first"; fails=1; }; done
  (( fails == 0 )) || { print -r -- ''; print -r -- "VERDICT 659 cleanup: FAIL (nothing was removed)"; exit 1; }
  for v in $ROOT $PG $PT; do
    if [[ -e $v && ! -f $v/$MARK ]]; then print -r -- "SKIP $v: not made by this script, left as is"; (( fails += 1 )); continue; fi
    rm -rf $v; [[ ! -e $v ]]; r=$?; ck $r cleanup-removed "$v"; (( fails += r ))
  done
  if (( fails == 0 )); then print -r -- ''; print -r -- "VERDICT 659 cleanup: PASS (venv root and both projects removed; evidence kept in $EV)"
  else print -r -- ''; print -r -- "VERDICT 659 cleanup: FAIL ($fails)"; fi
  ;;
*)
  print -r -- "usage: zsh $THIS preflight | setup <model> | judge | cleanup"
  print -r -- ''; print -r -- "VERDICT 659: FAIL (unknown step '${STEP}')"; exit 2
  ;;
esac
