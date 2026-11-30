#!/bin/zsh
# Task 676 adoption rehearsal (Engineer's sandbox only; Main does not run this). Everything runs through
# `zsh steps.zsh <step> <V>` against scratch copies under $TMPDIR/r676a; the real graftling repository, this Worktree,
# production and ~/.gemini are only read (not even read for ~/.gemini: a scratch HOME stands for it). Nothing is pushed.
#   - graftling: a clone of the dev checkout (dev, main, tags) with a main worktree; prep commits there, and the
#     rehearsal runs prep's printed merge and tag commands in the clone (never the push);
#   - GraphTraj: a clone of this Worktree's HEAD with the one-line pyproject change committed (Stage 2's change);
#   - production: a fake Harness whose .venv-runtime holds graftling v0.12.0 and GraphTraj 4c33c112 (what production
#     runs now, from Task 662), set up by that old product (graphtraj setup, Antigravity configuration --write);
#   - ~/.gemini/config: ADOPT676_HOME=$SB/home, whose .gemini/config/config.json holds an unrelated key and Sidecar;
#   - a `ps` stub (the sandbox refuses ps); T runs only tests matching -k "connectivity or sidecar" in 1 shard,
#     through the same run_test_shards.py entry, with the repository fixtures.
# Rehearsed STOPs: 00 on this Worktree's own pyproject (requirement still admits 0.12.0), I with the backup present.
#   zsh rehearse.zsh [V]
emulate -L zsh
setopt pipe_fail no_unset
SD=${0:A:h}
WT=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel)
H=${WT:h:h:h:h}
V=${1:-0.13.0}
SB=${TMPDIR:-/tmp}/r676a
OUT=$SD/rehearsal
CONDA=$HOME/miniconda3/bin/python3.13
SITE=$H/.venv-runtime/lib/python3.13/site-packages
G0=$H/.graphtraj/core/worktrees/graftling-dev
scrub() { sed -E -e 's/[^ <>]+ <[^ <>]+@[^ <>]+>/<author>/g' | sed -e "s|$H|<Harness>|g" -e "s|/private${TMPDIR:-/tmp}|<TMPDIR>|g" -e "s|${TMPDIR:-/tmp}|<TMPDIR>|g" -e "s|/private<TMPDIR>|<TMPDIR>|g" -e "s|$HOME|<HOME>|g" -e "s|${USER:-nobody}|<USER>|g"; }
q() { env -i HOME=$HOME PATH=/usr/bin:/bin TMPDIR=${TMPDIR:-/tmp} GIT_TERMINAL_PROMPT=0 "$@"; }
PROD=$(q git -C $WT rev-parse 4c33c112) || exit 1
rm -rf $SB $OUT; mkdir -p $SB/stub $SB/h $SB/w $SB/home/.gemini/config/sidecars/other-676 $OUT
print -r -- '#!/bin/sh
echo "  1 /sbin/launchd"' > $SB/stub/ps; chmod +x $SB/stub/ps
print -r -- '{"unrelated676": {"keep": true}, "sidecars": {"other-676": {"enabled": true}}}' > $SB/home/.gemini/config/config.json
print -r -- '{"command": "/bin/true", "args": []}' > $SB/home/.gemini/config/sidecars/other-676/sidecar.json

# graftling clone: dev checked out, main in a worktree
q git clone -q $G0 $SB/gdev && q git -C $SB/gdev branch -q main origin/main && q git -C $SB/gdev worktree add -q $SB/gmain main || exit 1
# GraphTraj clone with the pyproject change (Stage 2's one line)
q git clone -q $WT $SB/gt && q git -C $SB/gt checkout -q $(q git -C $WT rev-parse HEAD) || exit 1
major=${V%%.*} rest=${V#*.} minor=${rest%%.*}
$CONDA -I -c 'import sys; from pathlib import Path; p = Path(sys.argv[1]); t = p.read_text(); assert t.count("\"graftling>=0.12.0,<0.13\",") == 1; p.write_text(t.replace("\"graftling>=0.12.0,<0.13\",", sys.argv[2]))' $SB/gt/pyproject.toml "\"graftling>=$V,<$major.$(( minor + 1 ))\","
q git -C $SB/gt commit -qam "rehearsal: graftling requirement >=$V" || exit 1
# fake production: graftling v0.12.0 + GraphTraj 4c33c112 (production now)
mkdir -p $SB/w/gl $SB/w/gt
q git -C $G0 archive v0.12.0 | tar -x -C $SB/w/gl && q git -C $WT archive $PROD | tar -x -C $SB/w/gt
for d in $SB/w/gl $SB/w/gt; do (cd $SB/w && q $CONDA -m pip wheel -q --no-deps --no-build-isolation --no-cache-dir --disable-pip-version-check -w $SB/w/whl $d) 2>&1 | tail -2; done
q $CONDA -m venv $SB/h/.venv-runtime && q $SB/h/.venv-runtime/bin/python -m pip install -q --no-deps --no-index --disable-pip-version-check $SB/w/whl/*.whl || exit 1
for d in yaml _yaml click websockets; do cp -Rp $SITE/$d $SB/h/.venv-runtime/lib/python3.13/site-packages/; done
cp -Rp $SITE/(click|PyYAML|pyyaml|websockets)-*.dist-info(N) $SB/h/.venv-runtime/lib/python3.13/site-packages/
(cd $SB/h && q git init -q -b main && print -r -- '# fake Harness' > README.md && print -r -- '.venv-runtime/\ntmp/' > .gitignore \
   && q git add README.md .gitignore && q git -c user.name=r676 -c user.email=r676@invalid commit -qm fake)
(cd $SB/h && print y | q $SB/h/.venv-runtime/bin/graphtraj setup > $SB/fake-setup.txt 2>&1)
(cd $SB/h && q $SB/h/.venv-runtime/bin/python -m graphtraj.runtimes.antigravity.host configuration --project $SB/h --write > $SB/fake-ag.txt 2>&1)
print -r -- "fake production: $(q $SB/h/.venv-runtime/bin/python -I -c 'import importlib.metadata as m; print("graphtraj", m.version("graphtraj"), "graftling", m.version("graftling"))') (GraphTraj ${PROD[1,8]}) | files: $(cd $SB/h && find .agents .graphtraj -type f -maxdepth 4 | sort | tr '\n' ' ') | scratch ~/.gemini/config: $(cd $SB/home/.gemini/config && find . -type f | sort | tr '\n' ' ')" | scrub | tee $OUT/fake-production.txt

export ADOPT676_H=$SB/h ADOPT676_G=$SB/gdev ADOPT676_GM=$SB/gmain ADOPT676_STUB=$SB/stub ADOPT676_HOME=$SB/home
run() {  # $1 = output name, rest = the step
  local name=$1; shift
  print | zsh $SD/steps.zsh "$@" > $SB/$name.txt 2>&1; print -r -- "EXIT $?" >> $SB/$name.txt
  scrub < $SB/$name.txt > $OUT/$name.txt
  print -r -- "== $name: $(grep '^VERDICT ' $OUT/$name.txt | tail -1)"
}
ADOPT676_WT=$WT run 00-stop-this-worktree 00 $V          # this Worktree's pyproject still admits 0.12.0: STOP
export ADOPT676_WT=$SB/gt
run 00 00 $V
run prep prep $V incompatible
# Main's commands after the user confirms (the rehearsal runs the merge and the tag in the clone; never the push)
{ q git -C $SB/gmain merge -q --ff-only dev && q git -C $SB/gmain tag -a v$V -m "graftling $V (676)" && print -r -- "merge and tag v$V done in the clone (push not run)"; } 2>&1 | scrub | tee $OUT/tag.txt
run W W $V
ADOPT676_PYTEST_ARGS='-k "connectivity or sidecar"' ADOPT676_SHARDS=1 run T T $V
ADOPT676_PYTEST_ARGS='-k "connectivity or sidecar"' ADOPT676_SHARDS=1 run T-reuse T $V
run P P $V
run I I $V
run done done $V
run I-stop-backup-present I $V
run R R
print -r -- "after R: $(q $SB/h/.venv-runtime/bin/python -I -c 'import importlib.metadata as m; print("graphtraj", m.version("graphtraj"), "graftling", m.version("graftling"))'); config task_graph lines: $(grep -c task_graph $SB/h/.graphtraj/config.yml $SB/h/.graphtraj/core/config.yml 2>/dev/null | tr '\n' ' '); register_agentapi.py present: $([[ -e $SB/h/.agents/plugins/graphtraj/register_agentapi.py ]] && print yes || print no); scratch ~/.gemini/config: $(cd $SB/home/.gemini/config && find . -type f | sort | tr '\n' ' ') config.json: $(cat $SB/home/.gemini/config/config.json | tr -d '\n ')" | scrub | tee $OUT/after-R.txt
