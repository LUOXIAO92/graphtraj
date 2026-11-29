#!/bin/zsh
# Task 660 rehearsal (Engineer's sandbox only; Main does not run this). Runs the ordered list of steps.zsh through
# `zsh steps.zsh <step>` against scratch copies; real production, <Harness>/graftling, the Harness state and GitHub are
# only read. NOTHING here starts Antigravity or runs agy: the USER's agy session is standin660.py (spec D1.3).
#   zsh rehearse.zsh release   setup + 00 rel B P W G (real tests) GR rp gh C5 and their STOPs -> rehearsal/console-release.txt
#   zsh rehearse.zsh adopt     V Mpre I M Mr N Nr A Ar done, then the STOPs (Ar woken), R, I0  -> rehearsal/console-adopt.txt
#   graftling: a clone of <Harness>/graftling (main = v0.11.0 67b0fe9a checked out; dev at ebf20b4e in a second
#     worktree); its origin is a scratch bare repository standing in for GitHub (main = v0.11.0, dev = ebf20b4e,
#     HEAD -> main, so the tagless C5 install takes main after rp).
#   gh STAND-IN (fixture): serves Main's RETAINED real Windows record of Task 653 (run 46114515028: windows-tests from
#     attempt 2, claude-real-entry and dsh-windows-tests from attempt 1; graftling 67b0fe9a) as the dispatch run of the
#     release commit. 660 adds two test files that run never had: their per-file records are FIXTURES made from REAL
#     macOS runs of those files on the release commit (pytest --junitxml), added to a copy of attempt 2's artifact.
#   FAKE PRODUCTION (fixture, built by the real product): $FH with .venv-runtime = 653's REAL graphtraj wheel (afaaca41)
#     + 653's REAL graftling 0.11.0 wheel + production's click, PyYAML and websockets (copied read only); `graphtraj
#     setup` and the 653 product's own `configuration --write` (hook copy and the 3 entries, no Stop hook yet).
#     Task state: copies (task.yml, definitions) of every Task, so the Task graph is production's and valid. FIXTURES: another backup tmp/653/backup,
#     .agents/skills/fixture/SKILL.md, a Main continuity record naming the Claude Main.
#   STUBS (fixtures): `claude` (--version; -p answers a stream-json init + READY-660) and `ps` (prints $SB/ps.txt).
#   The Claude Main's turn end: the REAL Stop hook command that I wrote into settings.local.json, run with a Stop event
#     on stdin as Claude Code runs it (fixture event; the transcript is a fixture).
# Outputs: rehearsal/console-*.txt, rehearsal/raw/, rehearsal/raw-stop/, with the user's home, the Harness path and
# the scratch root replaced by <HOME>, <Harness> and <SCRATCH> (no user environment detail in committed files).
emulate -L zsh
setopt pipe_fail no_unset no_bg_nice
STAGE=${1:-}
SD=${0:A:h}
WT=$(git -C $SD rev-parse --show-toplevel)
REALH=${REHEARSE660_REALH:-${WT:h:h:h:h}}
REALS=$REALH/.venv-runtime/lib/python3.13/site-packages
REALSTATE=$REALH/.graphtraj/core/state
CONDA=$HOME/miniconda3/bin/python3.13
OUTD=$SD/rehearsal
SB=${${TMPDIR:-/tmp}:A}/r660
FH=$SB/project; FRT=$FH/.venv-runtime; FST=$FH/.graphtraj/core/state/tasks
GBASE=ebf20b4e02ebc9507e0bd6abcee172a83e36abe6
GMAIN0=67b0fe9aacc868c9c6b5a2818adc8449514221c4
GCOMMIT=84795a34af07b1ea62972cda3676b41b48bb5e48
T653=653-graftling-0-11-0-release-and-production-adoption; T660=660-antigravity-release-and-adoption; T516=516-low-priority-flaky-tests
RUN653=$REALSTATE/tasks/$T653/realhost/main-raw/windows   # Main's real records of run 46114515028
NEWFX=test_wheels_have_separate_owners             # the GR STOP fixture turns this test's PASSED line into FAILED
MAINID=11111111-2222-3333-4444-555555555660         # Main's Session (FIXTURE transcript name)
PSIDLE="1 Ss 0:01 /sbin/launchd (ps FIXTURE: an idle host)"
S=$SD/steps.zsh
RAW=$SB/out/raw; STOPS=$SB/out/raw-stop
cl() { env -i HOME=$HOME USER=${USER:-x} PATH=/usr/bin:/bin TMPDIR=$TMPDIR LANG=en_US.UTF-8 "$@"; }
extra=""; for v in HTTP_PROXY HTTPS_PROXY http_proxy https_proxy NO_PROXY no_proxy ALL_PROXY all_proxy SSL_CERT_FILE; do [[ -n ${(P)v:-} ]] && extra="$extra $v=${(P)v}"; done
common=(ADOPT660_H=$FH ADOPT660_WT=$WT ADOPT660_STUB=$SB/stub ADOPT660_PROJECTS=$SB/projects/-fake ADOPT660_VPROJECT=$SB/vproject
        ADOPT660_SCRATCH=$SB/scr ADOPT660_G=$SB/g ADOPT660_GDEV=$SB/gdev ADOPT660_GURL=$SB/origin.git ADOPT660_UVT=$SB/uvtool-660
        ADOPT660_GH=$SB/stub/gh ADOPT660_POLL_S=1 ADOPT660_APPEAR_S=10 ADOPT660_DONE_S=30
        ADOPT660_NOSNAP=1 ADOPT660_GWAIT=2 "ADOPT660_CLEAN_EXTRA=${extra# }")
run() { local out=$1 tag=$2; shift 2; print; print -r -- "######## rehearsal: $tag"; env $common ADOPT660_OUT=$out "$@"; print -r -- "######## exit=$? ($tag)"; }
now() { date -u +%Y-%m-%dT%H:%M:%SZ; }
tl() {  # FIXTURE transcript lines: $1 = id, $2 = tool name, $3 = input json, $4 = result text (json-escaped)
  local t=$(now)
  print -r -- '{"type":"assistant","sessionId":"'$MAINID'","timestamp":"'$t'","message":{"model":"claude-opus-5-5","content":[{"type":"tool_use","id":"'$1'","name":"'$2'","input":'$3'}]}}' >> $SB/projects/-fake/$MAINID.jsonl
  print -r -- '{"type":"user","sessionId":"'$MAINID'","timestamp":"'$t'","message":{"content":[{"type":"tool_result","tool_use_id":"'$1'","content":[{"type":"text","text":'$4'}]}]}}' >> $SB/projects/-fake/$MAINID.jsonl
}
turn_end() {  # the Claude Main's turn end: the REAL Stop hook command from settings.local.json, as Claude Code runs it
  local t=$(now) cmd
  print -r -- '{"type":"assistant","sessionId":"'$MAINID'","timestamp":"'$t'","message":{"model":"claude-opus-5-5","content":[{"type":"text","text":"Turn done (fixture)."}]}}' >> $SB/projects/-fake/$MAINID.jsonl
  cmd=$($CONDA -I -c 'import json, sys; d = json.load(open(sys.argv[1])); print(next(h["command"] for e in d["hooks"]["Stop"] for h in e["hooks"] if "graphtraj.runtimes.claude.stop_hook" in h["command"]))' $FH/.claude/settings.local.json)
  print -r -- "## FIXTURE turn end of the Claude Main: \$ $cmd  (stdin: a Stop event of Session $MAINID)"
  print -r -- '{"hook_event_name":"Stop","session_id":"'$MAINID'","transcript_path":"'$SB/projects/-fake/$MAINID.jsonl'","cwd":"'$FH'","permission_mode":"default","stop_hook_active":false,"last_assistant_message":"Turn done (fixture)."}' \
    | (cd $FH && cl /bin/sh -c "$cmd") | cut -c1-300
}
scrub() {  # $1 = file or directory under $SB/out -> the same under $OUTD, with user paths replaced
  local src=$1 dst=$OUTD/${1#$SB/out/} f
  [[ -d $src ]] && { mkdir -p $dst; for f in $src/**/*(N.); do
      [[ $f == */windows/run-*/(junit|real-entry)(|-a<->)/* || $f == */windows/run-*/*.log || $f == */windows/run-*/jobs.json ]] && continue
      mkdir -p ${$(print -r -- $OUTD/${f#$SB/out/}):h}; scrub $f; done; return; }
  mkdir -p ${dst:h}
  LC_ALL=C sed -e "s|$SB|<SCRATCH>|g" -e "s|${TMPDIR:A}|<TMPDIR>|g" -e "s|$REALH|<Harness>|g" -e "s|$HOME|<HOME>|g" -e "s|${USER:-nouser}|<USER>|g" $src > $dst
}

case $STAGE in
release)
rm -rf $SB $OUTD/raw $OUTD/raw-stop; mkdir -p $SB/stub $SB/gh $SB/projects/-fake $RAW $STOPS
{ print "## setup: graftling scratch clone + bare origin (GitHub stand-in)"
  git clone -q --bare --no-hardlinks $REALH/graftling $SB/origin.git && git -C $SB/origin.git update-ref refs/heads/dev $GBASE \
    && git -C $SB/origin.git update-ref refs/heads/main $GMAIN0 && git -C $SB/origin.git symbolic-ref HEAD refs/heads/main || exit 1
  git -C $SB/origin.git tag -d v0.12.0 > /dev/null 2>&1
  git clone -q --no-hardlinks $REALH/graftling $SB/g && git -C $SB/g checkout -q main && git -C $SB/g reset -q --hard $GMAIN0 \
    && git -C $SB/g branch -q -f dev $GBASE && git -C $SB/g worktree add -q $SB/gdev dev || exit 1
  git -C $SB/g tag -d v0.12.0 > /dev/null 2>&1
  git -C $SB/g remote set-url origin $SB/origin.git
  print -r -- "scratch graftling: main $(git -C $SB/g rev-parse main) | dev $(git -C $SB/g rev-parse dev) | origin main $(git -C $SB/origin.git rev-parse main) dev $(git -C $SB/origin.git rev-parse dev) HEAD -> $(git -C $SB/origin.git symbolic-ref HEAD)"
  print "## setup: STUB claude and ps"
  print -l '#!/bin/zsh' '# STUB claude (rehearsal fixture)' 'case " $* " in' \
    '  *" --version "*) print "2.1.330 (stub Claude Code, rehearsal fixture)" ;;' \
    '  *" -p "*) cat > /dev/null; print -r -- '"'"'{"type":"system","subtype":"init","model":"claude-opus-5-5","apiKeySource":"none"}'"'"'; print -r -- '"'"'{"type":"result","result":"READY-660 claude-opus-5-5 (stub, rehearsal fixture)"}'"'"' ;;' \
    '  *) print "stub claude: $*" ;;' 'esac' > $SB/stub/claude
  print -l '#!/bin/zsh' "# STUB ps (fixture): the sandbox refuses /bin/ps; prints the fixture listing $SB/ps.txt" "cat $SB/ps.txt 2>/dev/null; exit 0" > $SB/stub/ps
  print -r -- $PSIDLE > $SB/ps.txt
  print "## setup: the Windows FIXTURE artifact: a copy of Main's real attempt-2 JUnit of run 46114515028 + REAL macOS per-file records of the 2 test files 660's release adds (pytest --junitxml on the release commit)"
  A1=$RUN653/run-46114515028-a1 A2=$RUN653/run-46114515028-a2 J=$SB/gh/junit-a2
  mkdir -p $J && cp -Rp $A2/junit/. $J/ || exit 1
  git clone -q --no-hardlinks $SB/g $SB/grel && git -C $SB/grel fetch -q $SD/graftling-0.12.0.bundle "refs/heads/agent/660-graftling-0.12.0:refs/heads/rel" && git -C $SB/grel checkout -q rel || exit 1
  $CONDA -m venv --system-site-packages $SB/gvt && cp -Rp $REALS/websockets $REALS/websockets-*.dist-info $SB/gvt/lib/python3.13/site-packages/ \
    && $SB/gvt/bin/python -m pip install -q --disable-pip-version-check --no-deps --no-build-isolation --no-index -e $SB/grel > /dev/null 2>&1 || exit 1
  for tf in test_antigravity_host_657 test_antigravity_agy_659; do
    (cd $SB/grel && cl PYTHONPATH=src $SB/gvt/bin/python -m pytest -v -p no:cacheprovider -o junit_family=xunit1 --junitxml=$J/junit/$tf.xml tests/$tf.py > $J/logs/$tf.txt 2>&1); print -r -- "  $tf: exit $? | $(tail -1 $J/logs/$tf.txt)"
    $CONDA -I -c 'import sys; p = sys.argv[1]; t = open(p).read(); open(p, "w").write(t.replace(chr(34).join(["file=", "tests/"]), chr(34).join(["file=", "tests" + chr(92)])))' $J/junit/$tf.xml
  done
  $CONDA -I -c 'import json, sys; p = sys.argv[1]; d = json.load(open(p))
for name in sys.argv[2:]:
    d["files"].append({"file": f"tests/{name}.py", "log": f"logs\\{name}.txt", "outcome": "ended", "exit_code": 0, "pipe_closed": True, "elapsed_s": 1.0, "junit": f"junit\\{name}.xml"})
json.dump(d, open(p, "w"))' $J/files.json test_antigravity_host_657 test_antigravity_agy_659 || exit 1
  print -r -- '{"id": 46114515028, "name": "Windows tests", "path": ".github/workflows/windows.yml", "event": "workflow_dispatch", "status": "completed", "conclusion": "success", "head_sha": "'$GCOMMIT'", "run_attempt": 2, "run_started_at": "2026-11-28T06:21:58Z", "html_url": "https://github.com/LUOXIAO92/graftling/actions/runs/46114515028 (FIXTURE run object: Main real 653 records + 660 macOS per-file fixtures)"}' > $SB/gh/run.json
  cat > $SB/stub/gh <<EOF
#!/bin/zsh
# gh STAND-IN (rehearsal fixture): Main's retained run 46114515028 (+ 660's fixture records) as the dispatch run of $GCOMMIT.
print -r -- "gh \$*" >> $SB/gh/calls.txt
case "\$1 \$2" in
  "--version "*) print "gh version 0.0.0 (stand-in)" ;;
  "auth status") print "  Logged in to github.com account fixture (stand-in)" ;;
  "workflow run") touch $SB/gh/dispatched; print "Created workflow_dispatch event for windows.yml (stand-in)" ;;
  "run download") n=\${@[(i)-n]}; d=\${@[(i)-D]}; name=\${@[\$((n + 1))]}; dir=\${@[\$((d + 1))]}; mkdir -p \$dir
    case \$name in
      graftling-windows-junit-$GCOMMIT-2) cp -Rp $J/. \$dir/ ;;
      graftling-claude-real-entry-$GCOMMIT-1) cp -Rp $A1/real-entry/. \$dir/ ;;
      *) print -u2 "no artifact matches any of the names or patterns provided"; exit 1 ;;
    esac ;;
  api*) ep=\${@[-1]}
    case \$ep in
      *"/actions/runs?head_sha="*) [[ -e $SB/gh/dispatched ]] && print -r -- "{\"workflow_runs\": [\$(<$SB/gh/run.json)]}" || print -r -- '{"workflow_runs": []}' ;;
      */attempts/2/jobs*) cat $A2/jobs.json ;;
      */jobs/140890686467/logs) cat $A2/windows-tests.log ;;
      */jobs/140890687998/logs) cat $A2/claude-real-entry.log ;;
      */actions/runs/46114515028/artifacts*) print -r -- '{"artifacts": [{"name": "graftling-windows-junit-$GCOMMIT-1", "expired": false}, {"name": "graftling-windows-junit-$GCOMMIT-2", "expired": false}, {"name": "graftling-claude-real-entry-$GCOMMIT-1", "expired": false}]}' ;;
      */actions/runs/46114515028) cat $SB/gh/run.json ;;
      *) print -u2 "stand-in: unknown endpoint \$ep"; exit 1 ;;
    esac ;;
  *) print -u2 "stand-in: unknown gh \$*"; exit 1 ;;
esac
EOF
  chmod +x $SB/stub/claude $SB/stub/ps $SB/stub/gh
  print "## setup: FAKE PRODUCTION $FH (fixture built by the real product from 653's graphtraj afaaca41 and graftling 0.11.0 wheels)"
  W0T=$FST/$T653/adoption/wheels-afaaca41 W0G=$FST/$T653/adoption/wheels-0.11.0; mkdir -p $W0T $W0G
  cp -p $REALSTATE/tasks/$T653/adoption/wheels-afaaca41/* $W0T/ && cp -p $REALSTATE/tasks/$T653/adoption/wheels-0.11.0/* $W0G/ || exit 1
  mkdir -p $FH && git -C $FH init -q --initial-branch=main || exit 1
  print "# fake" > $FH/README.md; git -C $FH add README.md; git -C $FH -c user.name=x -c user.email=x@invalid commit -qm init
  $CONDA -m venv $FRT && $FRT/bin/python -m pip install -q --disable-pip-version-check --no-cache-dir --no-index --no-deps $W0T/graphtraj-0.1.0-*.whl $W0G/graftling-0.11.0-*.whl || exit 1
  D=$FRT/lib/python3.13/site-packages; for d in click 'click-*.dist-info' yaml _yaml '[Pp]y[Yy][Aa][Mm][Ll]-*.dist-info' websockets 'websockets-*.dist-info'; do cp -Rp $REALS/$~d(N) $D/; done
  (cd $FH && print y | cl $FRT/bin/graphtraj setup) > /dev/null || exit 1
  for c in $FH/.graphtraj/config.yml(N) $FH/.graphtraj/core/config.yml(N); do
    $CONDA -I -c 'import sys; p = sys.argv[1]; t = open(p).read(); open(p, "w").write(t.replace("state: .graphtraj/state", "state: .graphtraj/core/state"))' $c; done
  (cd $FH && cl $FRT/bin/python -m graphtraj.runtimes.claude.host configuration --project $FH --claude $SB/stub/claude --write) > /dev/null || exit 1
  # Every Task's task.yml and definitions (read only), so the fake Task graph has production's shape and is valid.
  for d in $REALSTATE/tasks/*(N/); do t=${d:t}; [[ -f $d/task.yml ]] || continue
    mkdir -p $FST/$t && cp -p $d/task.yml $FST/$t/ && { [[ ! -d $d/definitions ]] || cp -Rp $d/definitions $FST/$t/; } || exit 1; done
  print -r -- "fake Task state: $(print -l $FST/*/task.yml | grep -c .) Tasks (task.yml + definitions copied from the real state)"
  mkdir -p $FH/tmp/653/backup && print "other backup 653 (FIXTURE)" > $FH/tmp/653/backup/NOTE && touch $FH/tmp/653/backup/COMPLETE
  mkdir -p $FH/.agents/skills/fixture && print "# skill (FIXTURE; must stay untouched)" > $FH/.agents/skills/fixture/SKILL.md
  FR=$($FRT/bin/python -I -c 'import sys; from pathlib import Path; from graphtraj.workspace.runner_project import discover_runner_directory as d; print(d(Path(sys.argv[1])))' $FH); MS=$FR/main-sessions; mkdir -p $MS $FR/sessions
  print -r -- "fake production's Runner directory (the product's): ${FR#$FH/}"
  print -r -- '{"at": 1795247325.0, "connection": {"runtime": "claude", "session": "'$MAINID'"}, "entry": "claude:first-control", "previous": null, "runtime": "claude", "session": "'$MAINID'"}' > $MS/continuity.jsonl
  mkdir -p $FH/.graphtraj/swarm/sessions; : > $SB/projects/-fake/$MAINID.jsonl
  print "fake production: $($FRT/bin/python -I -c 'import importlib.metadata as m; print("graphtraj", m.version("graphtraj"), "graftling", m.version("graftling"))') | pip check: $($FRT/bin/python -m pip check --disable-pip-version-check 2>&1) | settings.local.json hooks: $($CONDA -I -c 'import json,sys; print(sorted(json.load(open(sys.argv[1])).get("hooks", {})))' $FH/.claude/settings.local.json) | hook copy: $(ls $FH/.claude/skills/graphtraj-claude-host/hooks | tr '\n' ' ') | other backups (fixture): $(ls -d $FH/tmp/*/backup | tr '\n' ' ')"
  print "\n## script hygiene"
  for f in $S $0; do
    specials=(${(k)parameters[(R)*special*]})
    assigned=(${(u)${(f)"$(grep -oE '(^|[ ;({])(local (-a )?)?[A-Za-z_][A-Za-z0-9_]*=' $f | sed -E 's/^[ ;({]//; s/^local (-a )?//; s/=$//')"}})
    hits=(${assigned:*specials}); intended=(HOME PATH TERM LANG TMPDIR USER path); other=(${hits:|intended})
    print -r -- "${f:t}: assigned names ${#assigned} | special names among them: ${hits:-none} | other than the intended (clean()'s env -i pass-throughs; path = the PATH array): ${other:-none}"
  done
  print "\$NAME: followed by a letter (zsh modifier trap) in steps.zsh: $(grep -cE '\$[A-Za-z_][A-Za-z0-9_]*:[A-Za-z]' $S) occurrences"
  print "zsh -n steps.zsh: $(zsh -n $S 2>&1 || true)(empty = OK) | zsh -n rehearse.zsh: $(zsh -n $0 2>&1 || true)(empty = OK)"
  print "user environment details in scripts/adopt-660 (home, user name): $(grep -rlE "$HOME|${USER:-nouser}" $SD --include='*.zsh' --include='*.py' --include='*.md' --include='*.txt' 2>/dev/null | grep -v '/rehearsal/' | tr '\n' ' ')(empty = none)"
  print "red line: agy invocations in scripts/adopt-660 (code lines that would run agy): $(grep -nE '(^|[;&|(] *)agy( |$)|agy -p|agy acp|--print|agentapi|google-antigravity' $S $SD/*.py | grep -v '^\S*:[0-9]*: *#' | grep -vc 'cd \$H && agy' )(expected: the USER's own printed 'cd <Harness> && agy' only)"
  print "git diff 56326b02 1cfc1a80 --name-only: $(git -C $WT diff --name-only 56326b02 1cfc1a80 | tr '\n' ' ')(= pyproject.toml only)"
  print "git diff 1cfc1a80 HEAD --name-only outside scripts/adopt-660/: $(git -C $WT diff --name-only 1cfc1a80 HEAD | grep -v '^scripts/adopt-660/' | tr '\n' ' ')(= none)"
  run $RAW "00 pre-rel" zsh $S 00; cp -p $RAW/00.txt $RAW/00-pre-rel.txt
  print "\n## STOP: rel with dev moved (then dev is reset to $GBASE)"
  echo moved > $SB/gdev/moved.txt && git -C $SB/gdev add moved.txt && git -C $SB/gdev -c user.name=x -c user.email=x@invalid commit -q -m 'dev moved (rehearsal)'
  run $STOPS "STOP: rel with dev moved" zsh $S rel
  print -r -- "after the STOP: dev $(git -C $SB/g rev-parse dev) main $(git -C $SB/g rev-parse main) tag v0.12.0 $(git -C $SB/g rev-parse -q --verify refs/tags/v0.12.0 || print absent) branch $(git -C $SB/g rev-parse -q --verify refs/heads/agent/660-graftling-0.12.0 || print absent)"
  git -C $SB/gdev reset -q --hard $GBASE
  run $RAW rel zsh $S rel
  run $RAW "00 post-rel (raw/00.txt is this run)" zsh $S 00
  run $RAW B zsh $S B
  run $RAW "STOP: I before V/GR/Windows (nothing changed; no I.txt is written)" zsh -fc "print | zsh $S I"; print -r -- "I.txt in raw/ after the STOP: $([[ -e $RAW/I.txt ]] && print PRESENT || print absent)"
  run $RAW "STOP: rp (confirmed) before the Windows workflow and G/GR passed" env ADOPT660_PUSH_CONFIRMED=yes zsh $S rp; cp -p $RAW/rp.txt $STOPS/rp-before-windows.txt
  print -r -- "after the STOP: origin main $(git -C $SB/origin.git rev-parse main) dev $(git -C $SB/origin.git rev-parse dev) tag v0.12.0 $(git -C $SB/origin.git rev-parse -q --verify refs/tags/v0.12.0 || print absent)"
  run $RAW "P (push the branch to the scratch origin; dispatch and judge through the gh stand-in)" zsh $S P
  print -r -- "after P: origin agent/660-graftling-0.12.0 $(git -C $SB/origin.git rev-parse -q --verify refs/heads/agent/660-graftling-0.12.0 || print absent) | origin main $(git -C $SB/origin.git rev-parse main) | gh stand-in calls: $(grep -c . $SB/gh/calls.txt)"
  run $RAW "W (observe the dispatch run again; no push, no dispatch)" zsh $S W
  grep -h '^EVIDENCE \|^VERDICT ' $RAW/W.txt
  run $RAW "STOP: rp (confirmed) before G/GR passed (Windows passed)" env ADOPT660_PUSH_CONFIRMED=yes zsh $S rp; cp -p $RAW/rp.txt $STOPS/rp-before-GR.txt
  print -r -- "\n## G: the step's own process starts at $(date +%T); it must exit only after its shards end, with the verdict as its last output"
  print -r -- "## G queue: a ps FIXTURE line shows another suite ('-m pytest') for ~5 s; G must wait for it in its own process"
  print -r -- "88 python -m pytest -q (ps FIXTURE: another suite)" > $SB/ps.txt; ( sleep 5; print -r -- $PSIDLE > $SB/ps.txt ) &
  run $RAW "G (-k: REAL tests incl. a repository fixture, 655's Stop hook tests, 658's Antigravity Main host tests, 659's subagent test, the MCP and intent tests)" env ADOPT660_PYTEST_ARGS="-k 'test_wheels_have_separate_owners or test_antigravity_main_host_658 or test_antigravity_subagent_659 or test_claude_main_finalize_655 or test_the_mcp_server_lists_subagents_and_tasks_only or test_intent_queries_find_create'" zsh $S G
  GREC=$(print -l $FST/$T660/adoption/G-*(N/om[1]))
  print -r -- "## G: the step's process exited at $(date +%T) | wait.txt: $(tr '\n' ';' < $GREC/wait.txt) | suite.txt last line: $(tail -1 $GREC/suite.txt)"
  print "## G record's PASSED lines (-rA, the per-test outcomes):"; grep -hoE '^PASSED tests/.*' $GREC/shards/*.log(N) | sort -u
  print "\n## STOP: GR on a COPY of that record in which $NEWFX's PASSED line is replaced by a FAILED line (FIXTURE: a NEW failure)"
  FX=$FST/$T660/adoption/G-99999999T999999-fixture; cp -Rp $GREC $FX && touch $FX
  for f in $FX/shards/*.log(N); do $CONDA -I -c 'import re, sys; p, s = sys.argv[1], sys.argv[2]; t = open(p).read(); open(p, "w").write(re.sub(r"(?m)^PASSED (\S*" + s + r"\S*)$", r"FAILED \1 - AssertionError (FIXTURE)", t))' $f $NEWFX; done
  print -r -- "fixture lines: $(grep -h -F -- "$NEWFX" $FX/shards/*.log | grep -E '^(PASSED|FAILED)' | tr '\n' ';')"
  run $STOPS "STOP: GR with a NEW failure (fixture record)" zsh $S GR
  mv $FX $SB/G-fixture-set-aside
  run $RAW "GR alone (re-judging the real rehearsal record; G already ran it at its end)" zsh $S GR
  print "\n## STOP: the product guard with one EXTRA changed file beyond scripts/adopt-660/ (a scratch clone of this Worktree's HEAD plus one commit to tests/test_tool_name_592.py)"
  git clone -q $WT $SB/wt-extra && print "# extra change (rehearsal)" >> $SB/wt-extra/tests/test_tool_name_592.py \
    && git -C $SB/wt-extra -c user.name=x -c user.email=x@invalid commit -qam 'extra change (rehearsal)' || exit 1
  run $STOPS "STOP: B with an extra changed file (guard; nothing built)" env ADOPT660_WT=$SB/wt-extra zsh $SB/wt-extra/scripts/adopt-660/steps.zsh B
  run $RAW "STOP: rp unconfirmed (after Windows and GR passed; rp.txt is rewritten by the confirmed rp below)" zsh $S rp; cp -p $RAW/rp.txt $STOPS/rp-unconfirmed.txt
  run $RAW "rp confirmed" env ADOPT660_PUSH_CONFIRMED=yes zsh $S rp
  run $RAW gh zsh $S gh
  run $RAW "C5 (FOREGROUND; source git+file:// scratch origin, no tag)" env ADOPT660_SOURCE="git+file://$SB/origin.git" zsh $S C5
} > $SB/out/console-release.txt 2>&1
scrub $SB/out/console-release.txt; scrub $RAW; scrub $STOPS; tail -3 $OUTD/console-release.txt ;;

adopt)
[[ -d $FH && -e $RAW/GR.ok ]] || { print "run the release stage first"; exit 1; }
{ run $RAW V zsh $S V
  print -r -- "77 0:10 $FH/.venv-runtime/bin/python -m graphtraj.execution.runner_worker $FH/.graphtraj/core/runner/sessions/999-x@engineer/launch.yml" > $SB/ps.txt
  run $RAW "STOP: Mpre with a member Worker running (ps FIXTURE line)" zsh $S Mpre; cp -p $RAW/Mpre.txt $STOPS/Mpre.txt
  print -r -- $PSIDLE > $SB/ps.txt
  run $RAW Mpre zsh $S Mpre
  run $RAW I zsh -fc "print | zsh $S I"
  print -r -- "after I: hook copy vs backup: $(diff -rq $SB/scr/backup/plugin $FH/.claude/skills/graphtraj-claude-host 2>&1 | tr '\n' ' ')(empty = identical) | Antigravity files: $(ls $FH/.agents/plugins/graphtraj $FH/.graphtraj/antigravity-host | tr '\n' ' ')"
  run $STOPS "STOP: I again (backup exists)" zsh -fc "print | zsh $S I"
  run $RAW M zsh $S M
  print "\n## FIXTURE: Main's transcript after I (M[b] calls, preceded by Claude Code's ToolSearch select:), timestamps now; then the turn ends"
  sleep 1
  tl ts1 ToolSearch '{"query":"select:mcp__graphtraj__subagents","max_results":1}' '"(fixture)"'
  tl m1 mcp__graphtraj__subagents '{"action":"execute","feature":"status","arguments":{}}' '"{\"agents\":[]} (fixture)"'
  tl m2 mcp__graphtraj__tasks '{"action":"execute","feature":"task_graph","arguments":{"view":"current","details":["660"]}}' '"{\"tasks\":[]} (fixture)"'
  turn_end
  run $RAW Mr zsh $S Mr
  run $RAW N zsh $S N
  print "\n## FIXTURE: Nr's child record n660, member mapping/end, archives, Main's saved notice/reply/swarm result"
  CA=$FH/.graphtraj/swarm/control/agents; MS=$FH/.graphtraj/core/runner/sessions/660-x@advisor; SS=$FH/.graphtraj/swarm/sessions
  mkdir -p $CA $MS $SS/s-member $SS/s-child
  print -r -- '{"name":"n660","agent":"ag-1","parent":"660-x@advisor","selection":{"configuration":"opus_coding_team.advisor","model":"claude-opus-5-5","tools":null},"executions":[{"id":"ex-1","state":"ended","outcome":"completed","error":null,"notification":"delivered"}],"retired_at":"2026-11-29T16:00:00Z"}' > $CA/ag-1.json
  print -l 'session: {id: "claude:m-1"}' 'task_id: "660"' 'role: opus_coding_team.advisor' 'execution_id: me-1' > $MS/mapping.yml
  print -l 'execution_id: me-1' 'outcome: completed' 'terminal_confirmed: true' > $MS/execution.yml
  print -r -- '{"header":{"id":"claude:m-1"}}' > $SS/s-member/session.jsonl
  print -r -- '{"type":"assistant","timestamp":"2026-11-29T16:00:00Z","message":{"content":[{"type":"tool_use","id":"tu1","name":"mcp__graphtraj__subagents","input":{"action":"execute","feature":"create"}}]}}' >> $SS/s-member/session.jsonl
  print -r -- '{"type":"user","timestamp":"2026-11-29T16:00:01Z","message":{"content":[{"type":"tool_result","tool_use_id":"tu1","content":[{"type":"text","text":"{\"agent\":\"ag-1\"}"}]}]}}' >> $SS/s-member/session.jsonl
  print -r -- '{"header":{"id":"claude:c-1","native":{"agentId":"ag-1"}}}' > $SS/s-child/session.jsonl
  print -r -- '{"type":"assistant","message":{"content":[{"type":"tool_use","id":"b1","name":"Bash","input":{"command":"echo n660-tool && sleep 20"}}]}}' >> $SS/s-child/session.jsonl
  print -r -- 'member reply (fixture): last_message "DONE-660"; status: {"configuration": "opus_coding_team.advisor", "model": "claude-opus-5-5"}' > $RAW/N-reply.txt
  print -r -- '[Graftling notice from 660-x@advisor · completed · execution 0a1b2c3d] done (fixture)' > $RAW/N-main-notice.txt
  print -r -- '{"tasks":[{"agent":"ag-member-1","alias":"660-x@advisor"}]} (fixture)' > $RAW/N.txt
  run $RAW Nr zsh $S Nr
  print "\n## correction 1: ps FIXTURE for A: the live Claude Main (claude --continue) with its own host child serving the Harness's claude-host config, and a budget timer"
  LIVEMAIN=("15320 1 S+ claude --continue (ps FIXTURE: the live Claude Main)"
            "15330 15320 S+ $FRT/bin/python -m graphtraj.runtimes.claude.host serve --config $FH/.graphtraj/claude-host/config.json"
            "23502 1 Ss $FRT/bin/python -I -m graphtraj.execution.budget_idle_timer $FH/.graphtraj/runner/sessions/660-x@advisor tok 1")
  print -l -- $LIVEMAIN > $SB/ps.txt
  AS=$STOPS/a-stray; mkdir -p $AS && cp -p $RAW/I.ok $RAW/Mr.txt $RAW/Nr.txt $AS/ || exit 1
  print -l -- $LIVEMAIN "15400 15320 S $FRT/bin/python -P -m graphtraj.runtimes.antigravity.host serve --config $FH/.graphtraj/antigravity-host/config.json (ps FIXTURE: a stray Antigravity host)" > $SB/ps.txt
  run $AS "STOP: A with the live Main's host AND a stray Antigravity host using production (expected STOP)" zsh $S A
  print -l -- $LIVEMAIN "15500 15320 S+ $FRT/bin/python -m graphtraj.runtimes.claude.host serve --config $FH/.graphtraj/claude-host/config.json (ps FIXTURE: a SECOND Claude host)" > $SB/ps.txt
  AS2=$STOPS/a-second-host; mkdir -p $AS2 && cp -p $RAW/I.ok $RAW/Mr.txt $RAW/Nr.txt $AS2/ || exit 1
  run $AS2 "STOP: A with a second Claude host (expected STOP: none exempt)" zsh $S A
  print -l -- $LIVEMAIN > $SB/ps.txt
  run $RAW "A (the live Main's host is information)" zsh $S A
  print "## FIXTURE: Main ends its turn after A (the REAL Stop hook; its checker is the stub claude)"
  turn_end
  print "## FIXTURE: a budget timer of member 660-x@advisor writes its timer file in the window (the Runner's own schedule)"
  FR=$($FRT/bin/python -I -c 'import sys; from pathlib import Path; from graphtraj.workspace.runner_project import discover_runner_directory as d; print(d(Path(sys.argv[1])))' $FH)
  mkdir -p $FR/sessions/660-x@advisor && print -r -- "token: fixture" > $FR/sessions/660-x@advisor/budget-timer.yml
  print "\n## STAND-IN for the USER's agy session at the Harness root (standin660.py read: one conversation, tasks task_graph and subagents status)"
  sleep 1; cl $CONDA -I $SD/standin660.py $FH read $RAW/A-session.txt; sed 's/^/  | /' $RAW/A-session.txt | cut -c1-400
  print "## FIXTURE: the Claude Main's [A-c] call after agy closed, then its turn ends"
  tl ac1 mcp__graphtraj__subagents '{"action":"execute","feature":"status","arguments":{}}' '"{\"agents\":[]} (fixture)"'
  turn_end
  run $RAW Ar zsh $S Ar
  print -r -- $PSIDLE > $SB/ps.txt
  run $RAW done zsh $S done
  print -l -- $LIVEMAIN > $SB/ps.txt
  print "\n## STOP: Ar after an agy session that made a control call (standin660.py woken) and a member execution record that changed meanwhile (FIXTURE), against a fresh A snapshot (own output directory)"
  W=$STOPS/woken; mkdir -p $W && cp -p $RAW/I.ok $RAW/Mr.txt $RAW/Nr.txt $W/ || exit 1
  run $W "A (fresh snapshot)" zsh $S A
  sleep 1; cl $CONDA -I $SD/standin660.py $FH woken $W/A-session.txt; sed 's/^/  | /' $W/A-session.txt | cut -c1-400
  FR=$($FRT/bin/python -I -c 'import sys; from pathlib import Path; from graphtraj.workspace.runner_project import discover_runner_directory as d; print(d(Path(sys.argv[1])))' $FH)
  mkdir -p $FR/sessions/660-x@advisor && print -r -- "execution: resumed (FIXTURE: a woken member writes its execution record)" >> $FR/sessions/660-x@advisor/execution.yml
  tl ac2 mcp__graphtraj__subagents '{"action":"execute","feature":"status","arguments":{}}' '"{\"agents\":[]} (fixture)"'
  turn_end
  run $W "STOP: Ar (expected FAIL)" zsh $S Ar
  print -r -- $PSIDLE > $SB/ps.txt
  print "\n## R (rollback) after the adoption, run from the backup's own copy of steps.zsh"
  run $RAW R zsh -fc "print | zsh $SB/scr/backup/tools/steps.zsh R"
  print -r -- "after R: fake production $($FRT/bin/python -I -c 'import importlib.metadata as m; print("graphtraj", m.version("graphtraj"), "graftling", m.version("graftling"))') | Antigravity files: $(ls -d $FH/.agents/plugins $FH/.graphtraj/antigravity-host 2>&1 | tr '\n' ' ') | skills: $(ls $FH/.agents/skills)"
  print "\n## I0 after R (sets the rolled-back run aside by MOVES), then I0 again (nothing to set aside)"
  run $RAW I0 zsh $S I0
  print -r -- "after I0: $(ls $SB/scr | tr '\n' ' ') | run1: $(ls $RAW/run1 2>/dev/null | tr '\n' ' ') | other backups (fixture): $(ls $FH/tmp/*/backup | tr '\n' ' ')"
  cp -p $RAW/I0.txt $RAW/I0-first.txt
  run $RAW "I0 again (I0.txt is rewritten; the first is I0-first.txt)" zsh $S I0
} > $SB/out/console-adopt.txt 2>&1
scrub $SB/out/console-adopt.txt; rm -rf $OUTD/raw $OUTD/raw-stop; scrub $RAW; scrub $STOPS; tail -3 $OUTD/console-adopt.txt ;;

*) print "usage: zsh $0 release|adopt"; exit 2 ;;
esac
