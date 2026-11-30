#!/bin/zsh
# Task 676 rehearsal (Engineer's sandbox only; Main does not run this). STAND-INS ONLY: no Antigravity, no agy, no
# agentapi, no real Claude. Runs `zsh steps.zsh preflight | setup | judge | cleanup` with the rehearsal knobs under
# TMPDIR: preflight once, then per case setup (same marked projects and venv), the stand-in sessions and judge;
# cleanup once at the end. Cases (README "Rehearsal"): good, no-handshake, push-fails, no-woke, token-file.
# The stand-in agentapi lives in the git-ignored .standin-bin/ of this directory: the host refuses an agentapi in
# the project or in any temporary directory (graftling push.executable_problem), and TMPDIR is one.
# The Claude children are GraphTraj's controlled CLI peer tests/claude_cli_fixture.py with standin_claude676.py, on
# PATH as `claude` with a scratch HOME. Dependencies come offline from <Harness>/.venv-runtime (V676_DEPS).
#   zsh rehearse.zsh [case...]
emulate -L zsh
setopt pipe_fail no_unset
SD=${0:A:h}
WT=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel)
H=${WT:h:h:h:h}
CASES=("$@"); (( ${#CASES} )) || CASES=(good no-handshake push-fails no-woke token-file)
SB=${TMPDIR:-/tmp}/r676
OUT=$SD/rehearsal
CONDA=$HOME/miniconda3/bin/python3.13
SITE=$H/.venv-runtime/lib/python3.13/site-packages
scrub() { sed -E -e 's/(^|[^0-9a-f])[0-9a-f]{48}([^0-9a-f]|$)/\1<token>\2/g' | sed -e "s|$H|<Harness>|g" -e "s|/private${TMPDIR:-/tmp}|<TMPDIR>|g" -e "s|${TMPDIR:-/tmp}|<TMPDIR>|g" -e "s|/private<TMPDIR>|<TMPDIR>|g" -e "s|$HOME|<HOME>|g" -e "s|${USER:-nobody}|<USER>|g"; }
rm -rf $SB $SD/.standin-bin; mkdir -p $SB/bin $SB/home $SB/fx $SB/deps $OUT $SD/.standin-bin
chmod 755 $SD/.standin-bin
for d in yaml _yaml click websockets; do [[ -e $SITE/$d ]] && ln -s $SITE/$d $SB/deps/$d; done
# The stand-in claude: standin_claude676.py, then the controlled peer with one added branch before 'helper-stop'.
$CONDA -I - $SD/standin_claude676.py $WT/tests/claude_cli_fixture.py $SB/bin/claude $CONDA <<'EOF'
import sys
from pathlib import Path
prelude, fixture, target, python = sys.argv[1:5]
anchor = "    elif text == 'helper-stop':"
text = Path(fixture).read_text()
assert text.count(anchor) == 1
Path(target).write_text(f'#!{python}\n' + Path(prelude).read_text() + '\n'
                        + text.replace(anchor, "    elif standin676(text):\n        pass\n" + anchor))
EOF
chmod +x $SB/bin/claude
print -r -- '{}' > $SB/home/.claude.json
export V676_HOME=$SB/home V676_CLAUDE=$SB/bin/claude V676_ROOT=$SB/root V676_PG=$SB/graftling-676 V676_PT=$SB/graphtraj-676 V676_DEPS=$SB/deps
run() {  # $1 = output name, rest = the step
  local name=$1; shift
  zsh $SD/steps.zsh "$@" > $SB/$name.txt 2>&1; print -r -- "EXIT $?" >> $SB/$name.txt
  scrub < $SB/$name.txt > $OUT/$name.txt
  print -r -- "== $name: $(grep '^VERDICT ' $OUT/$name.txt | tail -1)"
}
run preflight preflight
for case in $CASES; do
  export V676_EVIDENCE=$SB/ev-$case
  run $case-setup setup
  for label in g t; do
    if [[ $label == g ]]; then proj=$V676_PG plug=graftling; else proj=$V676_PT plug=graphtraj; fi
    (cd $SB && env -i HOME=$SB/home PATH=$SB/bin:/usr/bin:/bin TMPDIR=${TMPDIR:-/tmp} LANG=en_US.UTF-8 \
       CLAUDE_FIXTURE_HOME=$SB/fx STANDIN676_SLEEP=6 $V676_ROOT/venv/bin/python -I $SD/standin_agy676.py \
       $proj $plug $case $SB/brain-$case-$label/transcript_full.jsonl $SD/.standin-bin/$case-$label) > $SB/$case-standin-$label.txt 2>&1
    print -r -- "EXIT $?" >> $SB/$case-standin-$label.txt
    scrub < $SB/$case-standin-$label.txt > $OUT/$case-standin-$label.txt
    scrub < $SB/brain-$case-$label/transcript_full.jsonl > $OUT/$case-transcript-$label.jsonl
  done
  run $case-judge judge
done
run cleanup cleanup
rm -rf $SD/.standin-bin
