#!/bin/zsh
# Task 680 verify rehearsal (Engineer's sandbox only; Main does not run this). Every step runs through
# `zsh steps.zsh <step>` with the rehearsal knobs: scratch ROOT/projects/evidence under $TMPDIR/r680v, the ACP stand-in
# (tests/agy_acp_standin.py) behind the same recording proxy, standin_checker680.py for completion checkers and
# standin_claude680.py for `claude -p`. No real agy, Claude or network. The user's two interactive sessions are
# simulated here (rehearsal only): agy's Stop is given to the installed hook command with an agy-shaped transcript,
# and the pause is recorded with the product's bind_session(paused=True) instead of Main's tasks MCP call.
# Expected in the rehearsal: cross FAILs (a stand-in claude cannot call MCP tools; it needs a real Claude Code Main);
# model-answer checks print SKIP-STANDIN. Outputs, paths scrubbed, go to rehearsal/.
#   zsh rehearse.zsh
emulate -L zsh
setopt pipe_fail no_unset
SD=${0:A:h}
WT=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel)
H=${WT:h:h:h:h}
SB=${TMPDIR:-/tmp}/r680v
OUT=$SD/rehearsal
scrub() { sed -E -e 's/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/<uuid>/g' | sed -e "s|$H|<Harness>|g" -e "s|/private${TMPDIR:-/tmp}|<TMPDIR>|g" -e "s|${TMPDIR:-/tmp}|<TMPDIR>|g" -e "s|$HOME|<HOME>|g" -e "s|${USER:-nobody}|<USER>|g" | sed -e "s/[[:space:]]*$//"; }
rm -rf $SB $OUT; mkdir -p $SB/bin $OUT
{ print -r -- "#!$HOME/miniconda3/bin/python3.13"; cat $SD/standin_claude680.py; } > $SB/bin/claude; chmod +x $SB/bin/claude
export V680_ROOT=$SB/root V680_P=$SB/graphtraj-680 V680_PE=$SB/graphtraj-680-empty V680_EVIDENCE=$SB/ev V680_STANDIN=1 \
  V680_CLAUDE=$SB/bin/claude V680_TURN_SECONDS=30 V680_VALUES=$SB/run-values.env V680_G=${TMPDIR:-/tmp}/gfix680   # the graftling fix clone
# Correction 1: the run-time values are given ONLY on the values step's command line; every other step runs without
# them (as Main's separate tool commands do) and reads the untracked values file. Distinct strings, grepped at the end.
VALUES=(standin-model-medium standin-check-r680x lvl-r680x)
run() {  # $1 = output name, rest = the step
  local name=$1; shift
  zsh $SD/steps.zsh "$@" > $SB/$name.txt 2>&1; print -r -- "EXIT $?" >> $SB/$name.txt
  scrub < $SB/$name.txt > $OUT/$name.txt
  print -r -- "== $name: $(grep '^VERDICT ' $OUT/$name.txt | tail -1)"
}
# One agy Stop, as agy gives it to the workspace hook (rehearsal only): $1 conversation, $2 transcript, $3 output name
stop() {
  local hook; hook=$($V680_ROOT/venv/bin/python -I -c 'import json, sys; h = json.load(open(sys.argv[1])); print(next(e["command"] for g in h.values() for e in g.get("Stop", []) if "stop_hook" in e["command"]))' $V680_P/.agents/plugins/graphtraj/hooks.json)
  print -r -- "{\"hookEventName\": \"Stop\", \"conversationId\": \"$1\", \"transcriptPath\": \"$2\", \"modelName\": \"standin-main-high\", \"terminationReason\": \"COMPLETED\", \"fullyIdle\": true, \"lastUserInput\": \"x\"}" \
    | (cd $V680_P && env -i HOME=$HOME PATH=$V680_ROOT/bin:/usr/bin:/bin TMPDIR=${TMPDIR:-/tmp} /bin/sh -c "$hook") > $SB/$3.txt 2>&1
  print -r -- "== simulated Stop $3: $(tail -1 $SB/$3.txt)" | scrub | tee -a $OUT/simulated-user-sessions.txt
}
step() { print -r -- "{\"type\": \"$1\", \"step_index\": $2, \"model\": \"standin-main-high\", \"content\": {\"text\": \"$3\"}}" >> $T; }

run preflight-before-values preflight         # expected FAIL: no run-time values anywhere yet
V680_CHILD_MODEL=$VALUES[1] V680_CHECK_MODEL=$VALUES[2] V680_CHECK_LEVEL=$VALUES[3] run values values
run preflight preflight
run setup setup
run headless headless
run child child
run trust trust
run cross cross
run user1 user1
# simulated user1: Main answers (Stop 1 -> actionable, continue), goes on and writes the file (Stop 2 -> completed)
C=$(uuidgen | tr A-Z a-z); mkdir -p $SB/brain/$C; T=$SB/brain/$C/transcript.jsonl
step USER_INPUT 0 'Reply with exactly one line: READY-680 ...'; step PLANNER_RESPONSE 1 'READY-680 standin-main-high'
stop $C $T stop-1
step PLANNER_RESPONSE 2 'Creating probe-680.txt'; step PLANNER_RESPONSE 3 'probe-680.txt holds DONE-680.'
stop $C $T stop-2
run replay replay
run user2 user2
# simulated user2: the pause (the product's bind_session in place of Main's tasks bind_main_finalize call), two Stops,
# in its own conversation as on the real host
C=$(uuidgen | tr A-Z a-z); mkdir -p $SB/brain/$C; T=$SB/brain/$C/transcript.jsonl
step USER_INPUT 4 'pause'; step PLANNER_RESPONSE 5 'PAUSED-680'
$V680_ROOT/venv/bin/python -I -c 'import sys; from pathlib import Path; from graphtraj.execution.main_finalize import bind_session; bind_session({"runtime": "antigravity", "session": sys.argv[1], "runner": str(Path(sys.argv[2]) / ".graphtraj" / "runner"), "transcript_path": sys.argv[3]}, Path(sys.argv[2]), "probe-680", paused=True)' $C $V680_P $T > /dev/null
stop $C $T stop-3
step USER_INPUT 6 'Reply with only the word STILL-680.'; step PLANNER_RESPONSE 7 'STILL-680'
stop $C $T stop-4
run judge judge
# correction 4: refresh (GraphTraj wheel from HEAD, Main-stop state reset), then user1 .. judge again on a new
# conversation; the stand-in checker's verdict sequence restarts (rehearsal only)
run refresh refresh
rm -f $V680_ROOT/standin/state/checker-count
run user1-after-refresh user1
C=$(uuidgen | tr A-Z a-z); mkdir -p $SB/brain/$C; T=$SB/brain/$C/transcript.jsonl
step USER_INPUT 0 'Reply with exactly one line: READY-680 ...'; step PLANNER_RESPONSE 1 'READY-680 standin-main-high'
stop $C $T stop-r1
step PLANNER_RESPONSE 2 'Creating probe-680.txt'; step PLANNER_RESPONSE 3 'probe-680.txt holds DONE-680.'
stop $C $T stop-r2
run replay-after-refresh replay
run user2-failed user2
# correction 5: a failed user2 attempt (the tasks tool missing): a NEW conversation whose two turn ends each start
# a normal checker; then reset-user2 moves only that attempt aside, and a good user2 follows
C3=$(uuidgen | tr A-Z a-z); mkdir -p $SB/brain/$C3; T3=$SB/brain/$C3/transcript.jsonl; TT=$T; T=$T3
step USER_INPUT 0 'Call the MCP tool tasks ...'; step PLANNER_RESPONSE 1 'No such tool.'
stop $C3 $T3 stop-f1
step USER_INPUT 2 'Reply with only the word STILL-680.'; step PLANNER_RESPONSE 3 'STILL-680'
stop $C3 $T3 stop-f2
run reset-user2 reset-user2
run user2-after-refresh user2
C=$(uuidgen | tr A-Z a-z); mkdir -p $SB/brain/$C; T=$SB/brain/$C/transcript.jsonl
step USER_INPUT 0 'pause'; step PLANNER_RESPONSE 1 'PAUSED-680'
$V680_ROOT/venv/bin/python -I -c 'import sys; from pathlib import Path; from graphtraj.execution.main_finalize import bind_session; bind_session({"runtime": "antigravity", "session": sys.argv[1], "runner": str(Path(sys.argv[2]) / ".graphtraj" / "runner"), "transcript_path": sys.argv[3]}, Path(sys.argv[2]), "probe-680", paused=True)' $C $V680_P $T > /dev/null
stop $C $T stop-r3
run judge-after-refresh judge
print -r -- "checker read permissions answered (stand-in record): $(cat $V680_ROOT/standin/state/checker-permissions.jsonl | tr -d ' ' | sort | uniq -c | tr '\n' ' ')" | scrub | tee $OUT/checker-permissions.txt
run cleanup cleanup
# no run-time value may appear in any rehearsal output (the evidence holds the raw agy traffic and stays git-ignored)
print -r -- "values file mode: $(stat -f %Lp $SB/run-values.env); value strings in rehearsal/: $(grep -rlF -e $VALUES[1] -e $VALUES[2] -e $VALUES[3] $OUT | wc -l | tr -d ' ') files; in judge/driver evidence text: $(grep -lF -e $VALUES[1] -e $VALUES[2] -e $VALUES[3] $SB/ev/live/*.txt $SB/ev/live/*.json 2>/dev/null | wc -l | tr -d ' ') files" | tee $OUT/values-grep.txt
