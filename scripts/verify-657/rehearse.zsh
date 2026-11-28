#!/bin/zsh
# Task 657 rehearsal (Engineer's sandbox only; Main does not run this): steps.zsh's judge, offline, through
# `zsh steps.zsh W 46114515028` on Main's RETAINED records of 653's run 46114515028 attempt 2 (which passed), with
# 657's commit as a FIXTURE head_sha and artifact names (gh-standin.zsh):
#   W-absent:  attempt 2's real JUnit, which has no 657 test   -> expected VERDICT FAIL (657 tests absent, file not run)
#   W-fixture: attempt 2's real JUnit plus a FIXTURE per-file record and JUnit file for tests/test_antigravity_host_657.py
#              built from newtests-657.txt (each 'pass' passed, the 'posix-skip' one skipped as 'POSIX-only: ...')
#                                                              -> expected VERDICT PASS
# Also runs 00 as far as the sandbox lets it. Outputs, scrubbed of this machine's paths, go to rehearsal/.
#   zsh rehearse.zsh
emulate -L zsh
setopt pipe_fail no_unset
SD=${0:A:h}
WT=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel)
H=${WT:h:h:h:h}
RW=$H/.graphtraj/core/state/tasks/653-graftling-0-11-0-release-and-production-adoption/realhost/main-raw/windows
SHA=5bdcd37a3f5aa65caa691ebea27af26593dc4a0a
BR=agent/657-graftling-antigravity-host
SB=${TMPDIR:-/tmp}/r657
OUT=$SD/rehearsal
PY=$HOME/miniconda3/bin/python3.13
[[ -x $PY ]] || PY=/usr/bin/python3
scrub() { sed -e "s|$H|<Harness>|g" -e "s|${TMPDIR:-/tmp}|<TMPDIR>|g" -e "s|/private<TMPDIR>|<TMPDIR>|g" -e "s|$HOME|<HOME>|g" -e "s|pytest-of-$USER|pytest-of-<USER>|g"; }
rm -rf $SB; mkdir -p $SB/bin $OUT
cp $SD/gh-standin.zsh $SB/bin/gh; chmod +x $SB/bin/gh
# A scratch graftling with the bundle's commit (W reads the commit's test files from it); <Harness>/graftling is not written.
git clone -q --bare --shared --template= $H/graftling $SB/g.git && git -C $SB/g.git fetch -q $SD/graftling-657.bundle \
  "refs/heads/${BR}:refs/heads/$BR" || exit 1
# FIXTURE JUnit: attempt 2's artifact plus one per-file record for the 657 test file.
cp -Rp $RW/run-46114515028-a2/junit-a2 $SB/junit-fixture
$PY -I - $SB/junit-fixture $SD/newtests-657.txt <<'EOF'
import json, sys
from pathlib import Path
from xml.sax.saxutils import quoteattr
root, listing = Path(sys.argv[1]), Path(sys.argv[2])
cases = []
for line in listing.read_text(encoding="utf-8").splitlines():
    if not line.strip() or line.startswith("#"):
        continue
    outcome, node = line.split("\t", 1)
    name = node.split("::", 1)[1]
    body = '<skipped type="pytest.skip" message="POSIX-only: FIXTURE skip reason" />' if outcome == "posix-skip" else ""
    cases.append(f'<testcase classname="tests.test_antigravity_host_657" name={quoteattr(name)} '
                 f'file="tests\\test_antigravity_host_657.py" line="1" time="0.1">{body}</testcase>')
skipped = sum("skipped" in case for case in cases)
(root / "junit" / "test_antigravity_host_657.xml").write_text(
    '<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="pytest" errors="0" failures="0" '
    f'skipped="{skipped}" tests="{len(cases)}" time="1.0" hostname="FIXTURE">' + "".join(cases)
    + "</testsuite></testsuites>", encoding="utf-8")
(root / "logs" / "test_antigravity_host_657.txt").write_text("FIXTURE log\n", encoding="utf-8")
files = json.loads((root / "files.json").read_text(encoding="utf-8"))
files["files"].append({"file": "tests/test_antigravity_host_657.py", "log": "logs\\test_antigravity_host_657.txt",
                       "outcome": "ended", "exit_code": 0, "pipe_closed": True, "elapsed_s": 1.0,
                       "junit": "junit\\test_antigravity_host_657.xml"})
(root / "files.json").write_text(json.dumps(files), encoding="utf-8")
EOF
for case in absent fixture; do
  junit=$RW/run-46114515028-a2/junit-a2; [[ $case == fixture ]] && junit=$SB/junit-fixture
  print -l -- $RW $junit $SHA $SB/calls-$case.txt > $SB/conf
  env V657_G=$SB/g.git V657_GH=$SB/bin/gh V657_EVIDENCE=$SB/ev-$case V657_POLL_S=1 zsh $SD/steps.zsh W 46114515028 > $SB/W-$case.txt 2>&1
  print -r -- "EXIT $?" >> $SB/W-$case.txt
  scrub < $SB/W-$case.txt > $OUT/W-$case.txt
  for f in judgement.txt newtests.txt evidence.txt real-entry-judgement.txt; do
    [[ -f $SB/ev-$case/live/windows/run-46114515028-a2/$f ]] && scrub < $SB/ev-$case/live/windows/run-46114515028-a2/$f > $OUT/W-$case-$f
  done
  scrub < $SB/calls-$case.txt > $OUT/W-$case-gh-calls.txt
  print -r -- "== W $case: $(grep '^VERDICT ' $OUT/W-$case.txt | tail -1 | cut -c1-400)"
done
zsh $SD/steps.zsh 00 > $SB/00.txt 2>&1; print -r -- "EXIT $?" >> $SB/00.txt
scrub < $SB/00.txt > $OUT/00.txt
print -r -- "== 00: $(grep '^VERDICT ' $OUT/00.txt | tail -1)"
