#!/bin/zsh
# Task 680 adoption rehearsal (Engineer's sandbox only; Main does not run this). Every step runs through
# `zsh steps.zsh <step> <V>` against scratch copies under $TMPDIR/r680a; the real graftling repository, this Worktree
# and production are only read, ~/.gemini not even read (a scratch HOME stands for it). Nothing is pushed.
#   - graftling: a clone of the dev checkout (dev, main, tags) with a main worktree. prep first runs WITHOUT a section 7
#     record (expected STOP: the marking is the user's open decision), then the rehearsal adds a scratch-only
#     "- V is incompatible (REHEARSAL ONLY)" line in the clone (an arbitrary choice to exercise prep; NOT a decision)
#     and runs prep again, then prep's printed merge and tag commands in the clone (never the push);
#   - GraphTraj: a clone of this Worktree's HEAD with the one-line pyproject change committed (Stage 2's change);
#   - production: a fake Harness whose .venv-runtime holds graftling v0.13.1 and GraphTraj 96e502ba (676 stage 2c,
#     what production runs now), set up by that old product (graphtraj setup, Antigravity configuration --write);
#   - ~/.gemini/config: ADOPT680_HOME=$SB/home, whose .gemini/config/config.json holds an unrelated key and Sidecar;
#   - the checker override values are stand-in names (ADOPT680_CHECK_MODEL=standin-check-low, LEVEL=low);
#   - a `ps` stub (the sandbox refuses ps); T runs only -k "slices or stop_check" in 1 shard, through the same
#     run_test_shards.py entry, with the repository fixtures.
# Rehearsed STOPs: 00 on this Worktree's own pyproject (requirement still admits 0.13.1), prep without a recorded
# marking, I with the backup present.
#   zsh rehearse.zsh [V]
emulate -L zsh
setopt pipe_fail no_unset
SD=${0:A:h}
WT=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel)
H=${WT:h:h:h:h}
V=${1:-0.14.0}
SB=${TMPDIR:-/tmp}/r680a
OUT=$SD/rehearsal
CONDA=$HOME/miniconda3/bin/python3.13
SITE=$H/.venv-runtime/lib/python3.13/site-packages
G0=$H/.graphtraj/core/worktrees/graftling-dev
scrub() { sed -E -e 's/[^ <>]+ <[^ <>]+@[^ <>]+>/<author>/g' | sed -e "s|$H|<Harness>|g" -e "s|/private${TMPDIR:-/tmp}|<TMPDIR>|g" -e "s|${TMPDIR:-/tmp}|<TMPDIR>|g" -e "s|/private<TMPDIR>|<TMPDIR>|g" -e "s|$HOME|<HOME>|g" -e "s|${USER:-nobody}|<USER>|g" | sed -e "s/[[:space:]]*$//"; }
q() { env -i HOME=$HOME PATH=/usr/bin:/bin TMPDIR=${TMPDIR:-/tmp} GIT_TERMINAL_PROMPT=0 "$@"; }
PROD=$(q git -C $WT rev-parse 96e502ba) || exit 1
rm -rf $SB $OUT; mkdir -p $SB/stub $SB/h $SB/w $SB/home/.gemini/config/sidecars/other-680 $OUT
print -r -- '#!/bin/sh
echo "  1 /sbin/launchd"' > $SB/stub/ps; chmod +x $SB/stub/ps
print -r -- '{"unrelated680": {"keep": true}, "sidecars": {"other-680": {"enabled": true}}}' > $SB/home/.gemini/config/config.json
print -r -- '{"command": "/bin/true", "args": []}' > $SB/home/.gemini/config/sidecars/other-680/sidecar.json

# graftling clone: dev checked out, main in a worktree
q git clone -q $G0 $SB/gdev && q git -C $SB/gdev branch -q main origin/main && q git -C $SB/gdev worktree add -q $SB/gmain main || exit 1
# 680 correction 2: dev must contain the member hook fix; the rehearsal fast-forwards the clone's dev to it (Main/the user
# decide this for the real dev)
q git -C $SB/gdev fetch -q ${TMPDIR:-/tmp}/gfix680 agent/680-member-hook && q git -C $SB/gdev merge -q --ff-only FETCH_HEAD || exit 1
# GraphTraj clone with the pyproject change (Stage 2's one line)
q git clone -q $WT $SB/gt && q git -C $SB/gt checkout -q $(q git -C $WT rev-parse HEAD) || exit 1
major=${V%%.*} rest=${V#*.} minor=${rest%%.*}
$CONDA -I -c 'import sys; from pathlib import Path; p = Path(sys.argv[1]); t = p.read_text(); assert t.count("\"graftling>=0.13.0,<0.14\",") == 1; p.write_text(t.replace("\"graftling>=0.13.0,<0.14\",", sys.argv[2]))' $SB/gt/pyproject.toml "\"graftling>=$V,<$major.$(( minor + 1 ))\","
q git -C $SB/gt commit -qam "rehearsal: graftling requirement >=$V" || exit 1
# fake production: graftling v0.13.1 + GraphTraj 96e502ba (production now)
mkdir -p $SB/w/gl $SB/w/gt
q git -C $G0 archive v0.13.1 | tar -x -C $SB/w/gl && q git -C $WT archive $PROD | tar -x -C $SB/w/gt
for d in $SB/w/gl $SB/w/gt; do (cd $SB/w && q $CONDA -m pip wheel -q --no-deps --no-build-isolation --no-cache-dir --disable-pip-version-check -w $SB/w/whl $d) 2>&1 | tail -2; done
q $CONDA -m venv $SB/h/.venv-runtime && q $SB/h/.venv-runtime/bin/python -m pip install -q --no-deps --no-index --disable-pip-version-check $SB/w/whl/*.whl || exit 1
for d in yaml _yaml click websockets; do cp -Rp $SITE/$d $SB/h/.venv-runtime/lib/python3.13/site-packages/; done
cp -Rp $SITE/(click|PyYAML|pyyaml|websockets)-*.dist-info(N) $SB/h/.venv-runtime/lib/python3.13/site-packages/
(cd $SB/h && q git init -q -b main && print -r -- '# fake Harness' > README.md && print -r -- '.venv-runtime/\ntmp/' > .gitignore \
   && q git add README.md .gitignore && q git -c user.name=r680 -c user.email=r680@invalid commit -qm fake)
(cd $SB/h && print y | q $SB/h/.venv-runtime/bin/graphtraj setup > $SB/fake-setup.txt 2>&1)
(cd $SB/h && q $SB/h/.venv-runtime/bin/python -m graphtraj.runtimes.antigravity.host configuration --project $SB/h --write --gemini-config-dir $SB/home/.gemini/config > $SB/fake-ag.txt 2>&1)
print -r -- "fake production: $(q $SB/h/.venv-runtime/bin/python -I -c 'import importlib.metadata as m; print("graphtraj", m.version("graphtraj"), "graftling", m.version("graftling"))') (GraphTraj ${PROD[1,8]}) | files: $(cd $SB/h && find .agents .graphtraj -type f -maxdepth 4 | sort | tr '\n' ' ') | scratch ~/.gemini/config: $(cd $SB/home/.gemini/config && find . -type f | sort | tr '\n' ' ')" | scrub | tee $OUT/fake-production.txt

# Correction 1: the checker values come from the untracked values file verify-680's values step writes (given only on
# that command line), not from exported variables; distinct strings, grepped at the end.
VALUES=(gemini-4-neon-medium standin-check-r680x lvl-r680x)
V680_VALUES=$SB/run-values.env V680_CHILD_MODEL=$VALUES[1] V680_CHECK_MODEL=$VALUES[2] V680_CHECK_LEVEL=$VALUES[3] zsh $SD/../verify-680/steps.zsh values 2>&1 | scrub > $OUT/values.txt
export ADOPT680_VALUES=$SB/run-values.env ADOPT680_H=$SB/h ADOPT680_G=$SB/gdev ADOPT680_GM=$SB/gmain ADOPT680_STUB=$SB/stub ADOPT680_HOME=$SB/home
run() {  # $1 = output name, rest = the step
  local name=$1; shift
  print | zsh $SD/steps.zsh "$@" > $SB/$name.txt 2>&1; print -r -- "EXIT $?" >> $SB/$name.txt
  scrub < $SB/$name.txt > $OUT/$name.txt
  print -r -- "== $name: $(grep '^VERDICT ' $OUT/$name.txt | tail -1)"
}
ADOPT680_WT=$WT run 00-stop-this-worktree 00 $V          # this Worktree's pyproject still admits 0.13.1: STOP
export ADOPT680_WT=$SB/gt
run 00 00 $V
run prep-stop-unrecorded prep $V incompatible
# REHEARSAL ONLY, in the scratch clone: a section 7 record so prep can be exercised (not the user's decision)
$CONDA -I - $SB/gdev $V <<'PYEOF'
import sys
from pathlib import Path
root, version = Path(sys.argv[1]), sys.argv[2]
for name in ('PUBLIC_API.md', 'src/graftling/PUBLIC_API.md'):
    path = root / name
    text = path.read_text()
    anchor = 'Recorded classifications:\n\n'
    assert text.count(anchor) == 1
    path.write_text(text.replace(anchor, anchor + f'- {version} is incompatible (REHEARSAL ONLY, scratch clone).\n'))
PYEOF
q git -C $SB/gdev -c user.name=r680 -c user.email=r680@invalid commit -qam "rehearsal: section 7 record (scratch only)" || exit 1
run prep prep $V incompatible
# Main's commands after the user confirms (the rehearsal runs the merge and the tag in the clone; never the push)
{ q git -C $SB/gmain merge -q --ff-only dev && q git -C $SB/gmain tag -a v$V -m "graftling $V (680)" && print -r -- "merge and tag v$V done in the clone (push not run)"; } 2>&1 | scrub | tee $OUT/tag.txt
run W W $V
ADOPT680_PYTEST_ARGS='-k "slices or stop_check"' ADOPT680_SHARDS=1 run T T $V
ADOPT680_PYTEST_ARGS='-k "slices or stop_check"' ADOPT680_SHARDS=1 run T-reuse T $V
run P P $V
run I I $V
run done done $V
run I-stop-backup-present I $V
run R R
print -r -- "after R: $(q $SB/h/.venv-runtime/bin/python -I -c 'import importlib.metadata as m; print("graphtraj", m.version("graphtraj"), "graftling", m.version("graftling"))'); config task_graph lines: $(grep -c task_graph $SB/h/.graphtraj/config.yml $SB/h/.graphtraj/core/config.yml 2>/dev/null | tr '\n' ' '); register_agentapi.py present: $([[ -e $SB/h/.agents/plugins/graphtraj/register_agentapi.py ]] && print yes || print no); scratch ~/.gemini/config: $(cd $SB/home/.gemini/config && find . -type f | sort | tr '\n' ' ') config.json: $(cat $SB/home/.gemini/config/config.json | tr -d '\n ')" | scrub | tee $OUT/after-R.txt
$CONDA -I -c 'import json, sys; c = json.load(open(sys.argv[1])).get("checker", {}); print("after done, before R: production checker override equals the values file:", c == {"model": sys.argv[2], "reasoning_effort": sys.argv[3]})' $SB/h/tmp/680/predict/harness/.graphtraj/antigravity-host/config.json $VALUES[2] $VALUES[3] | tee -a $OUT/values-grep.txt
print -r -- "value strings in rehearsal/: $(grep -rlF -e $VALUES[1] -e $VALUES[2] -e $VALUES[3] $OUT | wc -l | tr -d ' ') files" | tee -a $OUT/values-grep.txt
