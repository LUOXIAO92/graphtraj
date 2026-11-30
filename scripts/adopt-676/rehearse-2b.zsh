#!/bin/zsh
# Task 676 stage 2b rehearsal (Engineer's sandbox only): prep and W of a follow-up release V (default 0.13.1) after
# the published v0.13.0, in scratch clones only (the real graftling checkouts, tags and production are only read):
#   prep-stop   PUBLIC_API.md section 7 has no "- V is ..." line: prep STOPs and writes nothing (dev unchanged)
#   prep        after a scratch dev commit adding that line to both PUBLIC_API.md copies and an "## Unreleased"
#               CHANGELOG heading: __version__, dsh/pi/claude-plugin manifests and the heading set to V
#   W           after the printed ff merge + tag in the clone (never pushed): the wheel's __version__ and its three
#               bundled manifests all V (the check the published v0.13.0 wheel fails)
# The marking for V is given through ADOPT676_RECORDED (rehearsal only); the real RECORDED list holds 0.13.0 only.
#   zsh rehearse-2b.zsh [V]
emulate -L zsh
setopt pipe_fail no_unset
SD=${0:A:h}
WT=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel)
H=${WT:h:h:h:h}
V=${1:-0.13.1}
SB=${TMPDIR:-/tmp}/r676b
OUT=$SD/rehearsal-2b
G0=$H/.graphtraj/core/worktrees/graftling-dev
scrub() { sed -E -e 's/[^ <>]+ <[^ <>]+@[^ <>]+>/<author>/g' | sed -e "s|$H|<Harness>|g" -e "s|/private${TMPDIR:-/tmp}|<TMPDIR>|g" -e "s|${TMPDIR:-/tmp}|<TMPDIR>|g" -e "s|/private<TMPDIR>|<TMPDIR>|g" -e "s|$HOME|<HOME>|g" -e "s|${USER:-nobody}|<USER>|g"; }
q() { env -i HOME=$HOME PATH=/usr/bin:/bin TMPDIR=${TMPDIR:-/tmp} GIT_TERMINAL_PROMPT=0 "$@"; }
rm -rf $SB $OUT; mkdir -p $SB/h/tmp $OUT
q git clone -q $G0 $SB/gdev && q git -C $SB/gdev branch -q main origin/main && q git -C $SB/gdev worktree add -q $SB/gmain main || exit 1
export ADOPT676_H=$SB/h ADOPT676_G=$SB/gdev ADOPT676_GM=$SB/gmain ADOPT676_RECORDED="$V:incompatible"
run() {  # $1 = output name, rest = the step
  local name=$1; shift
  print | zsh $SD/steps.zsh "$@" > $SB/$name.txt 2>&1; print -r -- "EXIT $?" >> $SB/$name.txt
  scrub < $SB/$name.txt > $OUT/$name.txt
  print -r -- "== $name: $(grep '^VERDICT ' $OUT/$name.txt | tail -1)"
}
before=$(q git -C $SB/gdev rev-parse dev)
run prep-stop prep $V incompatible
print -r -- "after prep-stop: dev unchanged: $([[ $(q git -C $SB/gdev rev-parse dev) == $before ]] && print yes || print NO); worktree clean: $([[ -z $(q git -C $SB/gdev status --porcelain) ]] && print yes || print NO)" | tee $OUT/prep-stop-after.txt
# what a real follow-up release adds on dev first (scratch only): the section 7 line and an Unreleased heading
q /usr/bin/python3 -I - $SB/gdev $V <<'EOF' || exit 1
import sys
from pathlib import Path
root, version = Path(sys.argv[1]), sys.argv[2]
for name in ('PUBLIC_API.md', 'src/graftling/PUBLIC_API.md'):
    path = root / name
    text = path.read_text()
    anchor = 'Recorded classifications:\n\n'
    assert text.count(anchor) == 1, name
    path.write_text(text.replace(anchor, anchor + f'- {version} is incompatible (rehearsal line).\n', 1))
changelog = root / 'CHANGELOG.md'
text = changelog.read_text()
first = text.index('\n## ')
changelog.write_text(text[:first] + '\n## Unreleased\n\n### Fixed\n\n- Rehearsal entry.\n' + text[first:])
EOF
q git -C $SB/gdev -c user.name=r676b -c user.email=r676b@invalid commit -qam "rehearsal: section 7 line and Unreleased for $V" || exit 1
run prep prep $V incompatible
q git -C $SB/gdev show --stat --format=%s HEAD | scrub | tee $OUT/prep-commit.txt
{ q git -C $SB/gmain merge -q --ff-only dev && q git -C $SB/gmain tag -a v$V -m "graftling $V (676)" && print -r -- "merge and tag v$V done in the clone (push not run)"; } 2>&1 | scrub | tee $OUT/tag.txt
export ADOPT676_WT=$WT
run W W $V
