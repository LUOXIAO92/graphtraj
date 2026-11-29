#!/bin/zsh
# Task 659 rehearsal (Engineer's sandbox only; Main does not run this). STAND-INS ONLY: no Antigravity, no agy
# command, no real Claude. Runs `zsh steps.zsh preflight | setup <model> | judge | cleanup` with the rehearsal knobs
# under TMPDIR. preflight once, then four cases; each case after the first re-runs setup over the same marked
# projects and venv (setup resets them), and cleanup runs once at the end. standin_agy.py sends the hook inputs in
# the real agy CLI session's shape (toolSummary in the hook args, not in the MCP arguments; Stop after every turn):
#   old-graftling      graftling 5bdcd37 (V659_GRAFTLING=base), what the first real session ran
#                                                                                   -> expected VERDICT FAIL
#                      (every host call refused: no matching association, as in the real host.log)
#   prev-graftling     graftling eead6ddc (V659_GRAFTLING=prev): toolSummary fixed, but the real native subagent
#                      (same agy process, no parent marker, empty lastUserInput) is served -> expected VERDICT FAIL
#                      (criterion 4 in both projects; GraphTraj: the subagent claims Main continuity)
#   r2-graftling       graftling 75f2b6da (V659_GRAFTLING=r2), what the second real session ran: the top-level
#                      SessionStart runs before the host listens, so nothing is bound and every call is denied
#                                                                                   -> expected VERDICT FAIL
#   good               the bundle's head ebf20b4e: the first prompted PreToolUse binds; the subagent is denied
#                                                                                   -> expected VERDICT PASS
# The Claude children are graftling's controlled CLI peer tests/claude_cli_fixture.py (a STAND-IN on PATH as
# `claude`, with a scratch HOME). Dependencies come offline from <Harness>/.venv-runtime (V659_DEPS).
# Outputs, scrubbed of this machine's paths and of the model id, go to rehearsal/.
#   zsh rehearse.zsh <model>
emulate -L zsh
setopt pipe_fail no_unset
SD=${0:A:h}
WT=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel)
H=${WT:h:h:h:h}
MODEL=${1:?usage: zsh rehearse.zsh <model>}
SB=${TMPDIR:-/tmp}/r659
OUT=$SD/rehearsal
CONDA=$HOME/miniconda3/bin/python3.13
SITE=$H/.venv-runtime/lib/python3.13/site-packages
FIXTURE=$H/.graphtraj/core/worktrees/graftling-dev/tests/claude_cli_fixture.py
scrub() { sed -e "s|$H|<Harness>|g" -e "s|/private${TMPDIR:-/tmp}|<TMPDIR>|g" -e "s|${TMPDIR:-/tmp}|<TMPDIR>|g" -e "s|/private<TMPDIR>|<TMPDIR>|g" -e "s|$HOME|<HOME>|g" -e "s|$MODEL|<model>|g" -e "s|${USER:-nobody}|<USER>|g"; }
rm -rf $SB; mkdir -p $SB/bin $SB/home $SB/fx $SB/deps $OUT
for d in yaml _yaml click websockets; do [[ -e $SITE/$d ]] && ln -s $SITE/$d $SB/deps/$d; done
{ print -r -- "#!$CONDA"; cat $FIXTURE; } > $SB/bin/claude; chmod +x $SB/bin/claude
print -r -- '{}' > $SB/home/.claude.json          # the stand-in "login" file graftling's availability check looks for
export V659_G=$H/graftling V659_ROOT=$SB/root V659_PG=$SB/graftling-659 V659_PT=$SB/graphtraj-659 V659_DEPS=$SB/deps
run() {  # $1 = output name, rest = the step
  local name=$1; shift
  zsh $SD/steps.zsh "$@" > $SB/$name.txt 2>&1; print -r -- "EXIT $?" >> $SB/$name.txt
  scrub < $SB/$name.txt > $OUT/$name.txt
  print -r -- "== $name: $(grep '^VERDICT ' $OUT/$name.txt | tail -1)"
}
run preflight preflight
for case in old-graftling prev-graftling r2-graftling good; do
  export V659_EVIDENCE=$SB/ev-$case
  case $case in old-graftling) export V659_GRAFTLING=base ;; prev-graftling) export V659_GRAFTLING=prev ;; r2-graftling) export V659_GRAFTLING=r2 ;; *) unset V659_GRAFTLING ;; esac
  run $case-setup setup $MODEL       # after the first case: a re-run over the marked projects and venv
  for label in g t; do
    if [[ $label == g ]]; then proj=$V659_PG plug=graftling; else proj=$V659_PT plug=graphtraj; fi
    (cd $SB && env -i HOME=$SB/home PATH=$SB/bin:/usr/bin:/bin TMPDIR=${TMPDIR:-/tmp} LANG=en_US.UTF-8 \
       CLAUDE_FIXTURE_HOME=$SB/fx $V659_ROOT/venv/bin/python -I $SD/standin_agy.py $proj $plug $case $proj/659-session.txt) \
      > $SB/$case-standin-$label.txt 2>&1
    print -r -- "EXIT $?" >> $SB/$case-standin-$label.txt
    scrub < $SB/$case-standin-$label.txt > $OUT/$case-standin-$label.txt
    scrub < $proj/659-session.txt > $OUT/$case-session-$label.txt
  done
  run $case-judge judge
  for label in g t; do scrub < $V659_EVIDENCE/live/$label/judgement.txt > $OUT/$case-judgement-$label.txt; done
done
# judge again over the good case's evidence: the earlier copies are renamed aside, never removed
run good-judge-again judge
(cd $V659_EVIDENCE/live && find . -maxdepth 1 | sort | sed 's/[0-9]\{8\}T[0-9]\{6\}/<time>/') > $OUT/good-evidence-listing.txt
print -r -- "== evidence after judging twice: $(tr '\n' ' ' < $OUT/good-evidence-listing.txt)"
run cleanup cleanup
