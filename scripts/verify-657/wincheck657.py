"""Task 657 step helper, beside verify-632/wincheck.py (steps.zsh runs both by path).

Run as: python -I wincheck657.py newtests DIR LIST
  newtests DIR LIST   each node id of LIST (lines '<outcome><TAB><node id>', '#' comments) in the merged per-file
                      JUnit files of the windows-tests artifact DIR (files.json, junit/*.xml): outcome 'pass' must
                      have passed; 'posix-skip' must be skipped with a reason starting 'POSIX-only: '. Absent,
                      failed or errored is a failure. Last line NEWTESTS PASS|FAIL.
Standard library only. Writes nothing.
"""
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "verify-632"))
from wincheck import PREFIX, load, nodeid  # noqa: E402


def outcomes(directory):
    """Each test case's outcome and skip reason in the artifact's per-file JUnit files."""
    found = {}
    files = os.path.join(directory, "files.json")
    for record in (load(files).get("files", []) if os.path.exists(files) else []):
        path = os.path.join(directory, (record.get("junit") or "").replace("\\", "/"))
        if not record.get("junit") or not os.path.exists(path):
            continue
        for case in ET.parse(path).getroot().iter("testcase"):
            bad = [child for child in case if child.tag in ("failure", "error")]
            skipped = [child for child in case if child.tag == "skipped"]
            if bad:
                found[nodeid(case)] = ("failed", (bad[0].get("message") or "")[:200])
            elif skipped:
                found[nodeid(case)] = ("skipped", skipped[0].get("message") or "")
            else:
                found[nodeid(case)] = ("passed", "")
    return found


def newtests(directory, list_file):
    wanted = [line.rstrip("\n").split("\t", 1) for line in open(list_file, encoding="utf-8")
              if line.strip() and not line.startswith("#")]
    found, good = outcomes(directory), 0
    print(f"--- the 657 tests on Windows: {len(wanted)}")
    for expected, node in wanted:
        state, text = found.get(node, ("absent", ""))
        ok = state == "passed" if expected == "pass" else (state == "skipped" and text.startswith(PREFIX))
        good += ok
        print(f"  {'OK ' if ok else 'BAD'} {state.upper()} (want {expected}) {node}" + (f" | {text}" if text and not ok else ""))
    print(f"NEWTESTS {'PASS' if good == len(wanted) else 'FAIL'} {good} of {len(wanted)} 657 tests as required")


if __name__ == "__main__":
    command, *rest = sys.argv[1:]
    {"newtests": newtests}[command](*rest)
