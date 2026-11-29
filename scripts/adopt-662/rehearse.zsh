#!/bin/zsh
# Task 662 rehearsal (Engineer's sandbox only; Main does not run this). Runs the ordered list of steps.zsh through
# `zsh steps.zsh <step>` against scratch copies; real production, the Harness state and GitHub are only read.
#   zsh rehearse.zsh        setup, then 00 B GR (+ STOP) G(-k) V Mpre (+ STOP) I (+ STOPs) M [stand-in M[b]] Mr (+ STOPs)
#                           N Nr done R I0  -> rehearsal/console.txt, rehearsal/raw/, rehearsal/raw-stop/
#   FAKE PRODUCTION (fixture, built by the real product): $FH with .venv-runtime = 660's REAL graphtraj wheel
#     (wheels-1cfc1a80) + 660's REAL graftling 0.12.0 wheel + production's click, PyYAML and websockets (copied read
#     only); `graphtraj setup`, the 1cfc1a80 product's own Claude configuration --write (hook copy, 3 entries with
#     655's Stop hook) and Antigravity configuration --write (the 4 plugin files): production's shape after 660.
#     Task state: copies (task.yml, definitions) of every Task. FIXTURES: another backup tmp/653/backup,
#     .agents/skills/fixture/SKILL.md, a continuity record, and the Claude Main's PAUSED binding (user_pause
#     {paused: true, revision: 1}, summary_issue '661', one earlier checker directory and Stop event), shaped as the
#     real one.
#   GR reuses Task 661's REAL record (read only). Its NEW-failure STOP uses a scratch COPY with one PASSED line made FAILED.
#   STUBS (fixtures): `claude` (--version; -p answers a stream-json init + READY-662) and `ps` (prints $SB/ps.txt).
#   The Claude Main's turn end: the REAL Stop hook command that settings.local.json names, run with a Stop event on
#     stdin as Claude Code runs it, against the PAUSED binding.
#   M[b]: standin662.py calls the REAL graphtraj-mcp of the fake production after I (task_graph, arguments {}) and
#     writes native-like transcript records (with the untimed api-request-blob and last-prompt copies).
# Outputs have the user's home, the Harness path, the scratch root and TMPDIR replaced by <HOME>, <Harness>, <SCRATCH>
# and <TMPDIR> (no user environment detail in committed files).
emulate -L zsh
setopt pipe_fail no_unset no_bg_nice
SD=${0:A:h}
WT=$(git -C $SD rev-parse --show-toplevel)
REALH=${REHEARSE662_REALH:-${WT:h:h:h:h}}
REALS=$REALH/.venv-runtime/lib/python3.13/site-packages
REALSTATE=$REALH/.graphtraj/core/state
CONDA=$HOME/miniconda3/bin/python3.13
OUTD=$SD/rehearsal
SB=${${TMPDIR:-/tmp}:A}/r662
FH=$SB/project; FRT=$FH/.venv-runtime; FST=$FH/.graphtraj/core/state/tasks
T660=660-antigravity-release-and-adoption; T661=661-task-graph-current-view-folds-root-history
G661=$REALSTATE/tasks/$T661/realhost/G-20261129T223510   # Task 661's REAL full suite record (read only)
NEWFX=test_wheels_have_separate_owners             # the GR STOP fixture turns this test's PASSED line into FAILED
MAINID=11111111-2222-3333-4444-555555555662         # Main's Session (FIXTURE transcript name)
PSIDLE="1 Ss 0:01 /sbin/launchd (ps FIXTURE: an idle host)"
S=$SD/steps.zsh
RAW=$SB/out/raw; STOPS=$SB/out/raw-stop
cl() { env -i HOME=$HOME USER=${USER:-x} PATH=/usr/bin:/bin TMPDIR=$TMPDIR LANG=en_US.UTF-8 "$@"; }
extra=""; for v in HTTP_PROXY HTTPS_PROXY http_proxy https_proxy NO_PROXY no_proxy ALL_PROXY all_proxy SSL_CERT_FILE; do [[ -n ${(P)v:-} ]] && extra="$extra $v=${(P)v}"; done
common=(ADOPT662_H=$FH ADOPT662_WT=$WT ADOPT662_STUB=$SB/stub ADOPT662_PROJECTS=$SB/projects/-fake ADOPT662_VPROJECT=$SB/vproject
        ADOPT662_SCRATCH=$SB/scr ADOPT662_G661=$G661 ADOPT662_GWAIT=2 "ADOPT662_CLEAN_EXTRA=${extra# }")
run() { local out=$1 tag=$2; shift 2; print; print -r -- "######## rehearsal: $tag"; env $common ADOPT662_OUT=$out "$@"; print -r -- "######## exit=$? ($tag)"; }
now() { date -u +%Y-%m-%dT%H:%M:%SZ; }
fr() { $FRT/bin/python -I -c 'import sys; from pathlib import Path; from graphtraj.workspace.runner_project import discover_runner_directory as d; print(d(Path(sys.argv[1])))' $FH; }
bind() { print -r -- $(fr)/main-sessions/finalize_$(print -rn -- "claude:$MAINID" | shasum -a 256 | cut -d' ' -f1); }
tl() {  # FIXTURE transcript lines: $1 = id, $2 = tool name, $3 = input json, $4 = result text (json-escaped)
  local t=$(now)
  print -r -- '{"type":"assistant","sessionId":"'$MAINID'","timestamp":"'$t'","message":{"model":"claude-opus-5-5","content":[{"type":"tool_use","id":"'$1'","name":"'$2'","input":'$3'}]}}' >> $SB/projects/-fake/$MAINID.jsonl
  print -r -- '{"type":"user","sessionId":"'$MAINID'","timestamp":"'$t'","message":{"content":[{"type":"tool_result","tool_use_id":"'$1'","content":[{"type":"text","text":'$4'}]}]}}' >> $SB/projects/-fake/$MAINID.jsonl
}
turn_end() {  # the Claude Main's turn end: the REAL Stop hook command from settings.local.json, as Claude Code runs it
  local t=$(now) cmd
  print -r -- '{"type":"assistant","sessionId":"'$MAINID'","timestamp":"'$t'","message":{"model":"claude-opus-5-5","content":[{"type":"text","text":"Turn done (fixture)."}]}}' >> $SB/projects/-fake/$MAINID.jsonl
  cmd=$($CONDA -I -c 'import json, sys; d = json.load(open(sys.argv[1])); print(next(h["command"] for e in d["hooks"]["Stop"] for h in e["hooks"] if "graphtraj.runtimes.claude.stop_hook" in h["command"]))' $FH/.claude/settings.local.json)
  print -r -- "## FIXTURE turn end of the Claude Main: \$ $cmd  (stdin: a Stop event of Session $MAINID; the binding is PAUSED)"
  print -r -- '{"hook_event_name":"Stop","session_id":"'$MAINID'","transcript_path":"'$SB/projects/-fake/$MAINID.jsonl'","cwd":"'$FH'","permission_mode":"default","stop_hook_active":false,"last_assistant_message":"Turn done (fixture)."}' \
    | (cd $FH && cl /bin/sh -c "$cmd") | cut -c1-300
  print -r -- "## after the turn end: stop-events.jsonl lines $(grep -c . $(bind)/stop-events.jsonl) | checker directories $(print -l $(bind)/checks/*(N/) | grep -c .) | session.yml user_pause: $(grep -A2 '^user_pause:' $(bind)/session.yml | tr '\n' ' ')"
}
scrub() {  # $1 = file or directory under $SB/out -> the same under $OUTD, with user paths replaced
  local src=$1 dst=$OUTD/${1#$SB/out/} f
  [[ -d $src ]] && { mkdir -p $dst; for f in $src/**/*(N.); do mkdir -p ${$(print -r -- $OUTD/${f#$SB/out/}):h}; scrub $f; done; return; }
  mkdir -p ${dst:h}
  LC_ALL=C sed -e "s|$SB|<SCRATCH>|g" -e "s|${TMPDIR:A}|<TMPDIR>|g" -e "s|$REALH|<Harness>|g" -e "s|$HOME|<HOME>|g" -e "s|${USER:-nouser}|<USER>|g" $src > $dst
}

rm -rf $SB $OUTD; mkdir -p $SB/stub $SB/projects/-fake $RAW $STOPS
{ print "## setup: STUB claude and ps"
  print -l '#!/bin/zsh' '# STUB claude (rehearsal fixture)' 'case " $* " in' \
    '  *" --version "*) print "2.1.330 (stub Claude Code, rehearsal fixture)" ;;' \
    '  *" -p "*) cat > /dev/null; print -r -- '"'"'{"type":"system","subtype":"init","model":"claude-opus-5-5","apiKeySource":"none"}'"'"'; print -r -- '"'"'{"type":"result","result":"READY-662 claude-opus-5-5 (stub, rehearsal fixture)"}'"'"' ;;' \
    '  *) print "stub claude: $*" ;;' 'esac' > $SB/stub/claude
  print -l '#!/bin/zsh' "# STUB ps (fixture): the sandbox refuses /bin/ps; prints the fixture listing $SB/ps.txt" "cat $SB/ps.txt 2>/dev/null; exit 0" > $SB/stub/ps
  chmod +x $SB/stub/claude $SB/stub/ps
  print -r -- $PSIDLE > $SB/ps.txt
  print "## setup: FAKE PRODUCTION $FH (fixture built by the real product from 660's graphtraj 1cfc1a80 and graftling 0.12.0 wheels)"
  W0T=$FST/$T660/adoption/wheels-1cfc1a80 W0G=$FST/$T660/adoption/wheels-0.12.0; mkdir -p $W0T $W0G
  cp -p $REALSTATE/tasks/$T660/adoption/wheels-1cfc1a80/* $W0T/ && cp -p $REALSTATE/tasks/$T660/adoption/wheels-0.12.0/* $W0G/ || exit 1
  mkdir -p $FH && git -C $FH init -q --initial-branch=main || exit 1
  print "# fake" > $FH/README.md; git -C $FH add README.md; git -C $FH -c user.name=x -c user.email=x@invalid commit -qm init
  $CONDA -m venv $FRT && $FRT/bin/python -m pip install -q --disable-pip-version-check --no-cache-dir --no-index --no-deps $W0T/graphtraj-0.1.0-*.whl $W0G/graftling-0.12.0-*.whl || exit 1
  D=$FRT/lib/python3.13/site-packages; for d in click 'click-*.dist-info' yaml _yaml '[Pp]y[Yy][Aa][Mm][Ll]-*.dist-info' websockets 'websockets-*.dist-info'; do cp -Rp $REALS/$~d(N) $D/; done
  (cd $FH && print y | cl $FRT/bin/graphtraj setup) > /dev/null || exit 1
  for c in $FH/.graphtraj/config.yml(N) $FH/.graphtraj/core/config.yml(N); do
    $CONDA -I -c 'import sys; p = sys.argv[1]; t = open(p).read(); open(p, "w").write(t.replace("state: .graphtraj/state", "state: .graphtraj/core/state"))' $c; done
  (cd $FH && cl $FRT/bin/python -m graphtraj.runtimes.claude.host configuration --project $FH --claude $SB/stub/claude --write) > /dev/null || exit 1
  (cd $FH && cl $FRT/bin/python -m graphtraj.runtimes.antigravity.host configuration --project $FH --write) > /dev/null || exit 1
  for d in $REALSTATE/tasks/*(N/); do t=${d:t}; [[ -f $d/task.yml ]] || continue
    mkdir -p $FST/$t && cp -p $d/task.yml $FST/$t/ && { [[ ! -d $d/definitions ]] || cp -Rp $d/definitions $FST/$t/; } || exit 1; done
  rm -f $FST/../task-index.json
  print -r -- "fake Task state: $(print -l $FST/*/task.yml | grep -c .) Tasks (task.yml + definitions copied from the real state)"
  mkdir -p $FH/tmp/653/backup && print "other backup 653 (FIXTURE)" > $FH/tmp/653/backup/NOTE && touch $FH/tmp/653/backup/COMPLETE
  mkdir -p $FH/.agents/skills/fixture && print "# skill (FIXTURE; must stay untouched)" > $FH/.agents/skills/fixture/SKILL.md
  FR=$(fr); MS=$FR/main-sessions; mkdir -p $MS $FR/sessions
  print -r -- "fake production's Runner directory (the product's): ${FR#$FH/}"
  print -r -- '{"at": 1795247325.0, "connection": {"runtime": "claude", "session": "'$MAINID'"}, "entry": "claude:first-control", "previous": null, "runtime": "claude", "session": "'$MAINID'"}' > $MS/continuity.jsonl
  B=$(bind); mkdir -p $B/checks/0000fixture && print -l "runtime: claude" "session: 00000000-0000-0000-0000-000000000662" "parent: $MAINID" "summary_issue: '661'" "# FIXTURE: an earlier checker, before the pause" > $B/checks/0000fixture/session.yml
  print -l "runtime: claude" "session: $MAINID" "connection:" "  runtime: claude" "  session: $MAINID" "  runner: $FR" "summary_issue: '661'" "cwd: $FH" \
    "user_pause:" "  paused: true" "  revision: 1" "activity:" "  trace_file: $SB/projects/-fake/$MAINID.jsonl" > $B/session.yml
  print -r -- '{"cwd": "'$FH'", "hook_event_name": "Stop", "permission_mode": "auto", "pid": 1, "received_at": 1795961147.8, "session_id": "'$MAINID'", "stop_hook_active": false}' > $B/stop-events.jsonl
  touch -t 202611290000 $B/checks/0000fixture
  print -r -- "FIXTURE paused binding (shaped as the real one): ${B#$FH/}/session.yml: $(tr '\n' ' ' < $B/session.yml)"
  mkdir -p $FH/.graphtraj/swarm/sessions; : > $SB/projects/-fake/$MAINID.jsonl
  print "fake production: $($FRT/bin/python -I -c 'import importlib.metadata as m; print("graphtraj", m.version("graphtraj"), "graftling", m.version("graftling"))') | pip check: $($FRT/bin/python -m pip check --disable-pip-version-check 2>&1) | settings.local.json hooks: $($CONDA -I -c 'import json,sys; print(sorted(json.load(open(sys.argv[1])).get("hooks", {})))' $FH/.claude/settings.local.json) | Antigravity files: $(ls $FH/.agents/plugins/graphtraj $FH/.graphtraj/antigravity-host | tr '\n' ' ') | other backups (fixture): $(ls -d $FH/tmp/*/backup | tr '\n' ' ')"
  print "\n## script hygiene"
  for f in $S $0; do
    specials=(${(k)parameters[(R)*special*]})
    assigned=(${(u)${(f)"$(grep -oE '(^|[ ;({])(local (-a )?)?[A-Za-z_][A-Za-z0-9_]*=' $f | sed -E 's/^[ ;({]//; s/^local (-a )?//; s/=$//')"}})
    hits=(${assigned:*specials}); intended=(HOME PATH TERM LANG TMPDIR USER path); other=(${hits:|intended})
    print -r -- "${f:t}: assigned names ${#assigned} | special names among them: ${hits:-none} | other than the intended (clean()'s env -i pass-throughs; path = the PATH array): ${other:-none}"
  done
  print "\$NAME: followed by a letter (zsh modifier trap) in steps.zsh: $(grep -cE '\$[A-Za-z_][A-Za-z0-9_]*:[A-Za-z]' $S) occurrences"
  print "zsh -n steps.zsh: $(zsh -n $S 2>&1 || true)(empty = OK) | zsh -n rehearse.zsh: $(zsh -n $0 2>&1 || true)(empty = OK)"
  print "user environment details in scripts/adopt-662 (home, user name): $(grep -rlE "$HOME|${USER:-nouser}" $SD --include='*.zsh' --include='*.py' --include='*.md' 2>/dev/null | grep -v '/rehearsal/' | tr '\n' ' ')(empty = none)"
  print "agy invocations in scripts/adopt-662: $(grep -nE '(^|[;&|(] *)agy( |$)|agy -p' $S $SD/*.py | grep -vc '^\S*:[0-9]*: *#')(expected: 0)"
  print "git diff 4c33c112 HEAD --name-only outside scripts/adopt-662/: $(git -C $WT diff --name-only 4c33c112 HEAD | grep -v '^scripts/adopt-662/' | tr '\n' ' ')(= none)"
  print "write calls to the Main binding in steps.zsh (bind_main_finalize, resume, a write to session.yml): $(grep -nE 'bind_main_finalize\(|bind_session\(|> *\$\(binding_dir\)' $S | grep -vc '^[0-9]*: *#')(expected: 0)"

  run $RAW 00 zsh $S 00
  run $RAW B zsh $S B
  run $RAW "GR (reuses Task 661's REAL record, read only)" zsh $S GR
  print "\n## STOP: GR on a scratch COPY of 661's record in which $NEWFX's PASSED line is replaced by a FAILED line (FIXTURE: a NEW failure)"
  FX=$SB/g661-fixture; cp -Rp $G661 $FX || exit 1
  for f in $FX/shards/*.log(N); do $CONDA -I -c 'import re, sys; p, s = sys.argv[1], sys.argv[2]; t = open(p).read(); open(p, "w").write(re.sub(r"(?m)^PASSED (\S*" + s + r"\S*)$", r"FAILED \1 - AssertionError (FIXTURE)", t))' $f $NEWFX; done
  print -r -- "fixture lines: $(grep -h -F -- "$NEWFX" $FX/shards/*.log | grep -E '^(PASSED|FAILED)' | tr '\n' ';')"
  mkdir -p $STOPS/gr-new && run $STOPS/gr-new "STOP: GR with a NEW failure (fixture copy)" env ADOPT662_G661=$FX zsh $S GR
  print -r -- "\n## G FALLBACK (own output directory raw-g): the step's own process starts at $(date +%T); it must exit only after its shards end, then 'GR g'"
  print -r -- "88 python -m pytest -q (ps FIXTURE: another suite)" > $SB/ps.txt; ( sleep 5; print -r -- $PSIDLE > $SB/ps.txt ) &
  mkdir -p $SB/out/raw-g && run $SB/out/raw-g "G fallback (-k: REAL tests incl. a repository fixture and 661's current-view tests)" env ADOPT662_PYTEST_ARGS="-k 'test_wheels_have_separate_owners or test_current_view or test_hot_read_uses_the_index'" zsh $S G
  print -r -- "## G: the step's process exited at $(date +%T)"
  run $RAW V zsh $S V
  LIVEMAIN=("15320 1 S+ claude --continue (ps FIXTURE: the live Claude Main)"
            "15330 15320 S+ $FRT/bin/python -m graphtraj.runtimes.claude.host serve --config $FH/.graphtraj/claude-host/config.json"
            "23502 1 Ss $FRT/bin/python -I -m graphtraj.execution.budget_idle_timer $FH/.graphtraj/core/runner/sessions/662-x@advisor tok 1")
  print -l -- $LIVEMAIN "77 1 S $FRT/bin/python -m graphtraj.execution.runner_worker $FH/.graphtraj/core/runner/sessions/999-x@engineer/launch.yml" > $SB/ps.txt
  mkdir -p $STOPS/mpre-worker && cp -p $RAW/B.txt $RAW/GR.txt $RAW/GR.ok $RAW/V.ok $STOPS/mpre-worker/ && run $STOPS/mpre-worker "STOP: Mpre with a member Worker running (ps FIXTURE line)" zsh $S Mpre
  print -l -- $LIVEMAIN > $SB/ps.txt
  run $RAW "Mpre (ps FIXTURE: the live Claude Main with its own host and a budget timer: a_guard exempts the host)" zsh $S Mpre
  print "\n## STOP: I with a stray \$RT process (ps FIXTURE: the Main's host still running, the USER did not /exit)"
  mkdir -p $STOPS/i-stray && cp -p $RAW/B.txt $RAW/GR.txt $RAW/GR.ok $RAW/V.ok $STOPS/i-stray/ && run $STOPS/i-stray "STOP: I with a stray process using production" zsh -fc "print | zsh $S I"
  print -r -- "after the STOP: backup $([[ -e $SB/scr/backup ]] && print PRESENT || print absent) | production graphtraj direct_url: $(grep -o 'wheels-[0-9a-f]*' $FRT/lib/python3.13/site-packages/graphtraj-0.1.0.dist-info/direct_url.json)"
  print -r -- $PSIDLE > $SB/ps.txt
  run $RAW I zsh -fc "print | zsh $S I"
  run $STOPS "STOP: I again (backup exists)" zsh -fc "print | zsh $S I"
  run $RAW M zsh $S M
  print "\n## STAND-IN M[b] (standin662.py inline): the REAL graphtraj-mcp of the fake production after I, task_graph with arguments {}; then the turn ends"
  sleep 1; cl $FRT/bin/python -I $SD/standin662.py $SB/projects/-fake/$MAINID.jsonl $MAINID $FH $FRT/bin/graphtraj-mcp inline
  turn_end
  run $RAW Mr zsh $S Mr
  print "\n## STOP: Mr with the task_graph result SAVED to a file (FIXTURE transcript in its own projects directory; the notice ends with a period after the path)"
  PSAVED=$SB/projects-saved/-fake; mkdir -p $PSAVED $STOPS/mr-saved && cp -p $SB/projects/-fake/$MAINID.jsonl $PSAVED/ && cp -p $RAW/I-install-end.epoch $STOPS/mr-saved/ || exit 1
  $CONDA -I -c 'import json, sys; p = sys.argv[1]; keep = [l for l in open(p) if "task_graph" not in l]; open(p, "w").writelines(keep)' $PSAVED/$MAINID.jsonl
  cl $FRT/bin/python -I $SD/standin662.py $PSAVED/$MAINID.jsonl $MAINID $FH $FRT/bin/graphtraj-mcp saved $PSAVED/$MAINID
  run $STOPS/mr-saved "STOP: Mr with the result saved to a file (expected FAIL)" env ADOPT662_PROJECTS=$PSAVED zsh $S Mr
  print "\n## STOP: the pause changed (FIXTURE: user_pause {paused: false, revision: 2} written into a scratch copy's binding, restored after)"
  B=$(bind); cp -p $B/session.yml $SB/session.yml.keep
  $CONDA -I -c 'import sys; p = sys.argv[1]; t = open(p).read(); open(p, "w").write(t.replace("  paused: true\n  revision: 1", "  paused: false\n  revision: 2"))' $B/session.yml
  mkdir -p $STOPS/pause-changed && cp -p $RAW/I-install-end.epoch $STOPS/pause-changed/ && run $STOPS/pause-changed "STOP: Mr with the pause changed (expected FAIL)" zsh $S Mr
  cp -p $SB/session.yml.keep $B/session.yml && print -r -- "binding restored: $(grep -A2 '^user_pause:' $B/session.yml | tr '\n' ' ')"
  run $RAW N zsh $S N
  print "\n## FIXTURE: Nr's child record n662, member mapping/end, archives, Main's saved notice/reply/swarm result"
  CA=$FH/.graphtraj/swarm/control/agents; MSS=$FH/.graphtraj/core/runner/sessions/662-x@advisor; SS=$FH/.graphtraj/swarm/sessions
  mkdir -p $CA $MSS $SS/s-member $SS/s-child
  print -r -- '{"name":"n662","agent":"ag-1","parent":"662-x@advisor","selection":{"configuration":"opus_coding_team.advisor","model":"claude-opus-5-5","tools":null},"executions":[{"id":"ex-1","state":"ended","outcome":"completed","error":null,"notification":"delivered"}],"retired_at":"2026-11-29T16:00:00Z"}' > $CA/ag-1.json
  print -l 'session: {id: "claude:m-1"}' 'task_id: "662"' 'role: opus_coding_team.advisor' 'execution_id: me-1' > $MSS/mapping.yml
  print -l 'execution_id: me-1' 'outcome: completed' 'terminal_confirmed: true' > $MSS/execution.yml
  print -r -- '{"header":{"id":"claude:m-1"}}' > $SS/s-member/session.jsonl
  print -r -- '{"type":"assistant","timestamp":"2026-11-29T16:00:00Z","message":{"content":[{"type":"tool_use","id":"tu1","name":"mcp__graphtraj__subagents","input":{"action":"execute","feature":"create"}}]}}' >> $SS/s-member/session.jsonl
  print -r -- '{"type":"user","timestamp":"2026-11-29T16:00:01Z","message":{"content":[{"type":"tool_result","tool_use_id":"tu1","content":[{"type":"text","text":"{\"agent\":\"ag-1\"}"}]}]}}' >> $SS/s-member/session.jsonl
  print -r -- '{"header":{"id":"claude:c-1","native":{"agentId":"ag-1"}}}' > $SS/s-child/session.jsonl
  print -r -- '{"type":"assistant","message":{"content":[{"type":"tool_use","id":"b1","name":"Bash","input":{"command":"echo n662-tool && sleep 20"}}]}}' >> $SS/s-child/session.jsonl
  print -r -- 'member reply (fixture): last_message "DONE-662"; status: {"configuration": "opus_coding_team.advisor", "model": "claude-opus-5-5"}' > $RAW/N-reply.txt
  print -r -- '[Graftling notice from 662-x@advisor · completed · execution 0a1b2c3d] done (fixture)' > $RAW/N-main-notice.txt
  print -r -- '{"tasks":[{"agent":"ag-member-1","alias":"662-x@advisor"}]} (fixture)' > $RAW/N.txt
  run $RAW Nr zsh $S Nr
  run $RAW done zsh $S done
  print "\n## R (rollback) after the adoption, run from the backup's own copy of steps.zsh"
  run $RAW R zsh -fc "print | zsh $SB/scr/backup/tools/steps.zsh R"
  print -r -- "after R: fake production $($FRT/bin/python -I -c 'import importlib.metadata as m; print("graphtraj", m.version("graphtraj"), "graftling", m.version("graftling"))') | graphtraj direct_url: $(grep -o 'wheels-[0-9a-f]*' $FRT/lib/python3.13/site-packages/graphtraj-0.1.0.dist-info/direct_url.json) | Antigravity files: $(ls $FH/.agents/plugins/graphtraj $FH/.graphtraj/antigravity-host | tr '\n' ' ') | skills: $(ls $FH/.agents/skills)"
  run $RAW I0 zsh $S I0
  print -r -- "after I0: $(ls $SB/scr | tr '\n' ' ') | run1: $(ls $RAW/run1 2>/dev/null | tr '\n' ' ') | other backups (fixture): $(ls $FH/tmp/*/backup | tr '\n' ' ')"
  cp -p $RAW/I0.txt $RAW/I0-first.txt
  run $RAW "I0 again (I0.txt is rewritten; the first is I0-first.txt)" zsh $S I0
} > $SB/out/console.txt 2>&1
scrub $SB/out/console.txt; scrub $RAW; scrub $STOPS; scrub $SB/out/raw-g; tail -3 $OUTD/console.txt
