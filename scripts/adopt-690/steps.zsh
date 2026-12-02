#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 690 adoption steps: upgrade <Harness>/.venv-runtime to this Worktree's
# committed GraphTraj wheel (keeping graftling 0.14.0 unchanged, with a complete
# backup for rollback), remove legacy bin/agent-runner, and verify the installed
# public `graphtraj delivery` CLI and `graphtraj-mcp` against isolated scratch
# directories under TMPDIR only (never real HOME for isolated probes).
#
# Run one step at a time:  zsh <this file> <00|W|I|V|done|R>
#   00     Main, read only. Dialog: none. Checks Worktree clean, TARGET=HEAD,
#          TMPDIR outside Harness, RT has python+graphtraj+graphtraj-mcp,
#          graftling == 0.14.0 in RT, no existing backup, and reports whether
#          RT/bin/agent-runner currently exists.
#   W      Main. Dialog: none. Exports `git archive TARGET`, builds GraphTraj
#          wheel into <Harness>/tmp/690/wheels (SHA256SUMS + COMMIT), validates
#          wheel entry_points.txt [console_scripts] (no agent-runner), metadata,
#          `pip check`, `graphtraj --help`, `graphtraj delivery --help`, and
#          absence of bin/agent-runner in an isolated scratch venv under TMPDIR.
#          Never touches RT.
#   I      THE USER (normal Terminal, no host using .venv-runtime). Dialog: none.
#          Refuses if backup exists, Worktree dirty, or wheel/COMMIT != TARGET.
#          Backs up RT to <Harness>/tmp/690/backup, installs wheel with
#          --force-reinstall --no-deps --no-index, removes legacy
#          RT/bin/agent-runner if still present, verifies absence, pip check,
#          `graphtraj doctor` in <Harness>, help exits 0, graftling == 0.14.0.
#          Never touches prior backups (662, 676, 680, 687).
#   V|done Main (after I). Dialog: none.
#          Falsifiable verification against real installed CLI/MCP (doctor in
#          <Harness>; isolated CLI/MCP probes under TMPDIR with isolated HOME);
#          writes scrubbed summary to <Harness>/tmp/690/raw/V-summary.txt.
#   R      THE USER (normal Terminal, no host using .venv-runtime). Dialog: none.
#          Restores RT from backup (moving replaced venv to backup/after-install-<ts>)
#          and verifies bin/agent-runner matches the backup.
#
# Rehearsal overrides (Engineer only; Main/user leave unset):
#   ADOPT690_H, ADOPT690_WT, ADOPT690_RT, ADOPT690_SCR, ADOPT690_BUILD_PYTHON

emulate -L zsh
setopt pipe_fail no_unset no_bg_nice extended_glob

THIS=${0:A}
SD=${0:A:h}
STEP=${1:-}

if [[ -f $SD/HARNESS ]]; then
  H0=$(<$SD/HARNESS)
  WT0=$(<$SD/WORKTREE)
  RT0=$(<$SD/RT)
  SCR0=${SD:h:h}
else
  WT0=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel 2>/dev/null)
  H0=${WT0:h:h:h:h}
  RT0=$H0/.venv-runtime
  SCR0=$H0/tmp/690
fi

H=${ADOPT690_H:-$H0}
WT=${ADOPT690_WT:-$WT0}
RT=${ADOPT690_RT:-$RT0}
SCR=${ADOPT690_SCR:-$SCR0}
RAW=$SCR/raw
BK=$SCR/backup
WHEELS=$SCR/wheels

path=($HOME/.local/bin /opt/homebrew/bin /usr/local/bin $path)
clean() { env -i HOME=$HOME USER=${USER:-} PATH=${(j.:.)path} TERM=${TERM:-xterm} TMPDIR=${TMPDIR:-/tmp} LANG=${LANG:-en_US.UTF-8} "$@"; }
gg() { clean GIT_TERMINAL_PROMPT=0 git "$@"; }
say() { print -- "\n### $*"; }
next() { print -- "\n==> next (paste as is): $*"; }

OK=1
ck() {
  if [[ $1 == 0 ]]; then
    print -r -- "CHECK 690 $2: PASS${3:+ ($3)}"
  else
    print -r -- "CHECK 690 $2: FAIL${3:+ ($3)}"
    OK=0
  fi
}

verdict() {
  if (( OK )); then
    mkdir -p $RAW 2>/dev/null
    touch $RAW/$1.ok
    print -r -- ""
    print -r -- "VERDICT 690 $1: PASS"
    next "$2"
    return 0
  fi
  print -r -- ""
  print -r -- "VERDICT 690 $1: FAIL (see the FAIL and STOP lines)"
  next "$3"
  return 1
}

settle() {
  grep -qE ': FAIL|^STOP' $1 && OK=0
  grep -q '^END-OF-STEP$' $1 || { print -r -- "STOP: step ended before END-OF-STEP"; OK=0; }
}

target() { gg -C $WT rev-parse HEAD; }
site_packages() { local s=($1/lib/python*/site-packages(N)); print -r -- ${s[1]:-}; }

graftling_version() {
  clean $RT/bin/python -I -c 'import importlib.metadata as m; print(m.version("graftling"))' 2>/dev/null || true
}

prod_versions() {
  clean $RT/bin/python -I -c 'import importlib.metadata as m; print("graphtraj", m.version("graphtraj"), "| graftling", m.version("graftling"))' 2>&1
}

resolve_build_python() {
  if [[ -n ${ADOPT690_BUILD_PYTHON:-} ]]; then
    print -r -- $ADOPT690_BUILD_PYTHON
    return 0
  fi
  if [[ -x $RT/bin/python ]]; then
    local bp
    bp=$(clean $RT/bin/python -I -c 'import sys; print(sys._base_executable)' 2>/dev/null || true)
    if [[ -n $bp && -x $bp ]]; then
      print -r -- $bp
      return 0
    fi
  fi
  if [[ -x $HOME/miniconda3/bin/python3.13 ]]; then
    print -r -- $HOME/miniconda3/bin/python3.13
  else
    command -v python3
  fi
}

mkdir -p $RAW 2>/dev/null
rm -f $RAW/$STEP.ok 2>/dev/null

case $STEP in
00)
  say "00 Main, read only. Dialog: none."
  {
    [[ ${${TMPDIR:-/tmp}:A}/ != ${H:A}/* ]]; ck $? "00 TMPDIR ${TMPDIR:-/tmp} is outside the Harness"
    T=$(target)
    [[ -n $T ]]; ck $? "00 TARGET=HEAD resolved ($T)"
    [[ -z $(gg -C $WT status --porcelain) ]]; ck $? "00 Worktree $WT is clean"
    [[ -x $RT/bin/python && -x $RT/bin/graphtraj && -x $RT/bin/graphtraj-mcp ]]; ck $? "00 target venv has python, graphtraj, and graphtraj-mcp ($RT)"
    gv=$(graftling_version)
    [[ $gv == 0.14.0 ]]; ck $? "00 graftling version in RT is 0.14.0" "found: ${gv:-none}"
    [[ ! -e $BK ]]; ck $? "00 no existing backup at $BK"
    print -r -- "  installed now (info): $(prod_versions)"
    if [[ -e $RT/bin/agent-runner || -L $RT/bin/agent-runner ]]; then
      print -r -- "  bin/agent-runner (info): present ($RT/bin/agent-runner)"
    else
      print -r -- "  bin/agent-runner (info): absent ($RT/bin/agent-runner)"
    fi
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $RAW/00.txt
  settle $RAW/00.txt
  verdict 00 "zsh $THIS W" "fix the failed preflight check and rerun: zsh $THIS 00"
  ;;

W)
  say "W Main. Build GraphTraj wheel from git archive TARGET and verify in scratch venv. Dialog: none."
  {
    [[ ${${TMPDIR:-/tmp}:A}/ != ${H:A}/* ]]; ck $? "W TMPDIR ${TMPDIR:-/tmp} is outside the Harness"
    T=$(target)
    [[ -n $T ]]; ck $? "W TARGET=HEAD resolved ($T)"
    [[ -z $(gg -C $WT status --porcelain) ]]; ck $? "W Worktree $WT is clean"
    [[ -x $RT/bin/python && $(graftling_version) == 0.14.0 ]]; ck $? "W RT ready and graftling == 0.14.0 (RT untouched)"

    BUILD_PY=$(resolve_build_python)
    [[ -n $BUILD_PY && -x $BUILD_PY ]]; ck $? "W base/build python resolved ($BUILD_PY)"

    WTMP=${${TMPDIR:-/tmp}:A}/adopt-690-W-$(date +%Y%m%dT%H%M%S)-$$
    mkdir -p $WTMP
    trap "rm -rf '$WTMP'" EXIT

    rm -rf $WHEELS && mkdir -p $WHEELS $WTMP/wsrc
    gg -C $WT archive $T | tar -x -C $WTMP/wsrc
    ck $? "W exported git archive $T"

    clean $BUILD_PY -m pip wheel --no-deps --no-build-isolation --disable-pip-version-check --no-cache-dir -q -w $WHEELS $WTMP/wsrc
    WHL=($WHEELS/graphtraj-*.whl(N))
    (( $#WHL == 1 )); ck $? "W built GraphTraj wheel (${WHL[1]:t})"

    (cd $WHEELS && shasum -a 256 *.whl > SHA256SUMS && cat SHA256SUMS) && print -r -- "graphtraj $T" > $WHEELS/COMMIT
    ck $? "W wrote SHA256SUMS and COMMIT in $WHEELS"

    ep_info=$(clean $BUILD_PY -I - "$WHL[1]" <<'PYEOF'
import configparser
import sys
import zipfile

wheel_path = sys.argv[1]
expected = {"graphtraj", "graphtraj-mcp", "graphtraj-session", "graphtraj-tool"}

with zipfile.ZipFile(wheel_path) as zf:
    ep_names = [n for n in zf.namelist() if n.endswith(".dist-info/entry_points.txt")]
    assert len(ep_names) == 1, f"expected 1 entry_points.txt, got {ep_names}"
    ep_text = zf.read(ep_names[0]).decode("utf-8")

cp = configparser.ConfigParser()
cp.optionxform = str
cp.read_string(ep_text)
assert cp.has_section("console_scripts"), f"missing [console_scripts] in {ep_names[0]}"
console = set(cp.options("console_scripts"))
all_ep = {opt for sec in cp.sections() for opt in cp.options(sec)}
assert "agent-runner" not in console, f"unexpected agent-runner in console_scripts: {sorted(console)}"
assert "agent-runner" not in all_ep, f"unexpected agent-runner in entry_points: {sorted(all_ep)}"
assert console == expected, f"console_scripts mismatch: got {sorted(console)}, expected {sorted(expected)}"
print("console_scripts=" + ",".join(sorted(console)))
PYEOF
    )
    ck $? "W wheel entry_points.txt [console_scripts] exact and free of agent-runner" "$ep_info"

    SV=$WTMP/venv
    clean $BUILD_PY -m venv $SV
    ck $? "W created scratch venv under TMPDIR ($SV)"

    rt_sp=$(site_packages $RT)
    sv_sp=$(site_packages $SV)
    clean $BUILD_PY - "$rt_sp" "$sv_sp" <<'PYEOF'
import shutil, sys
from pathlib import Path

src, dst = Path(sys.argv[1]), Path(sys.argv[2])
for item in sorted(src.iterdir()):
    name = item.name
    if (
        name == "graphtraj"
        or name.startswith("graphtraj-")
        or name == "pip"
        or name.startswith("pip-")
        or name == "__pycache__"
    ):
        continue
    target = dst / name
    if target.exists() or target.is_symlink():
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        else:
            target.unlink()
    if item.is_dir() and not item.is_symlink():
        shutil.copytree(item, target, symlinks=True)
    else:
        shutil.copy2(item, target, follow_symlinks=False)
PYEOF
    ck $? "W seeded scratch venv with RT site-packages (including graftling, excluding graphtraj)"

    clean $SV/bin/python -m pip install --no-deps --no-index --disable-pip-version-check --no-cache-dir -q $WHL[1]
    ck $? "W installed ${WHL[1]:t} --no-deps --no-index into scratch venv"

    meta=$(clean $SV/bin/python -I - "$WTMP/wsrc/pyproject.toml" <<'PYEOF'
import importlib.metadata as m, sys, tomllib
from pathlib import Path

expected = tomllib.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["project"]
dist = m.distribution("graphtraj")
assert dist.metadata["Name"] == expected["name"], (dist.metadata["Name"], expected["name"])
assert dist.version == expected["version"], (dist.version, expected["version"])
gv = m.version("graftling")
assert gv == "0.14.0", gv
print(f"name={dist.metadata['Name']} version={dist.version} graftling={gv}")
PYEOF
    )
    ck $? "W verified wheel metadata in scratch venv" "$meta"

    pc=$(clean $SV/bin/python -m pip check --disable-pip-version-check 2>&1)
    ck $? "W scratch venv pip check" "${pc[1,120]}"

    help_out=$(clean $SV/bin/graphtraj --help 2>&1)
    help_rc=$?
    [[ $help_rc == 0 ]] \
      && print -r -- "$help_out" | grep -qE '(^|[[:space:]])delivery([[:space:]]|$)' \
      && ! print -r -- "$help_out" | grep -qi 'agent-runner'
    ck $? "W scratch venv graphtraj --help lists delivery and has no agent-runner"

    clean $SV/bin/graphtraj delivery --help > /dev/null 2>&1
    ck $? "W scratch venv graphtraj delivery --help exits 0"

    [[ ! -e $SV/bin/agent-runner && ! -L $SV/bin/agent-runner ]]
    ck $? "W scratch venv bin/ has no agent-runner"

    print -r -- "END-OF-STEP"
  } 2>&1 | tee $RAW/W.txt
  settle $RAW/W.txt
  verdict W "zsh $THIS I    (run by THE USER in a normal Terminal after stopping hosts using .venv-runtime)" "inspect $RAW/W.txt and rerun: zsh $THIS W"
  ;;

I)
  say "I THE USER (normal Terminal, no host using .venv-runtime). Dialog: none."
  rm -f $RAW/I.started
  {
    [[ ! -e $BK ]] || { print -r -- "STOP: $BK already exists; never overwrites a backup"; exit 1; }
    [[ -z $(gg -C $WT status --porcelain) ]] || { print -r -- "STOP: Worktree $WT is not clean"; exit 1; }
    T=$(target)
    [[ -n $T ]] || { print -r -- "STOP: cannot resolve TARGET=HEAD"; exit 1; }
    [[ -f $WHEELS/COMMIT && -f $WHEELS/SHA256SUMS ]] || { print -r -- "STOP: wheel metadata missing in $WHEELS; run W first"; exit 1; }
    [[ $(<$WHEELS/COMMIT) == "graphtraj $T" ]] || { print -r -- "STOP: $WHEELS/COMMIT ($(<$WHEELS/COMMIT)) does not match TARGET $T; rerun W"; exit 1; }
    WHL=($WHEELS/graphtraj-*.whl(N))
    (( $#WHL == 1 )) || { print -r -- "STOP: expected exactly one graphtraj wheel in $WHEELS"; exit 1; }
    (cd $WHEELS && shasum -a 256 -c SHA256SUMS > /dev/null 2>&1) || { print -r -- "STOP: SHA256SUMS check failed in $WHEELS"; exit 1; }
    [[ -x $RT/bin/python && $(graftling_version) == 0.14.0 ]] || { print -r -- "STOP: target venv $RT missing or graftling != 0.14.0"; exit 1; }
    ck 0 "I pre-install checks passed (clean Worktree, wheel/COMMIT match $T, SHA256SUMS ok, graftling 0.14.0)"

    mkdir -p $BK/tools && chmod 700 $BK
    cp -p $THIS $BK/tools/steps.zsh
    print -r -- $H  > $BK/tools/HARNESS
    print -r -- $WT > $BK/tools/WORKTREE
    print -r -- $RT > $BK/tools/RT
    if [[ -e $RT/bin/agent-runner || -L $RT/bin/agent-runner ]]; then
      ar_before=present
    else
      ar_before=absent
    fi
    {
      print -r -- "before: $(prod_versions)"
      print -r -- "before_agent_runner: $ar_before"
    } > $BK/versions.txt

    cp -Rp $RT $BK/venv && diff -rq $RT $BK/venv > /dev/null
    ck $? "I backup venv copied and verified at $BK/venv (before_agent_runner=$ar_before)"
    (( OK )) || { print -r -- "STOP: backup failed; target venv untouched"; exit 1; }
    touch $BK/COMPLETE $RAW/I.started

    clean $RT/bin/python -m pip install --force-reinstall --no-deps --no-index --disable-pip-version-check --no-cache-dir -q $WHL[1]
    ck $? "I installed ${WHL[1]:t} with --force-reinstall --no-deps --no-index into $RT"

    if [[ -e $RT/bin/agent-runner || -L $RT/bin/agent-runner ]]; then
      rm -f $RT/bin/agent-runner
      print -r -- "  removed legacy script: $RT/bin/agent-runner"
    elif [[ $ar_before == present ]]; then
      print -r -- "  legacy bin/agent-runner already removed during reinstall"
    fi
    [[ ! -e $RT/bin/agent-runner && ! -L $RT/bin/agent-runner ]]
    ck $? "I legacy bin/agent-runner absent ($RT/bin/agent-runner)"

    pc=$(clean $RT/bin/python -m pip check --disable-pip-version-check 2>&1)
    ck $? "I pip check" "${pc[1,120]}"

    doc_out=$(cd $H && clean $RT/bin/graphtraj doctor 2>&1)
    doc_rc=$?
    print -r -- "$doc_out" | head -20 | sed 's/^/  doctor: /'
    ck $doc_rc "I graphtraj doctor in $H exits 0"

    clean $RT/bin/graphtraj delivery --help > /dev/null 2>&1
    ck $? "I installed graphtraj delivery --help exits 0"

    clean $RT/bin/graphtraj runtimes --help > /dev/null 2>&1
    ck $? "I installed graphtraj runtimes --help exits 0"

    clean $RT/bin/graphtraj uninstall --help > /dev/null 2>&1
    ck $? "I installed graphtraj uninstall --help exits 0"

    gv=$(graftling_version)
    [[ $gv == 0.14.0 ]]; ck $? "I graftling remains 0.14.0" "found: ${gv:-none}"
    print -r -- "  installed now: $(prod_versions)"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $RAW/I.txt
  settle $RAW/I.txt
  if (( ! OK )) && [[ -e $RAW/I.started ]]; then
    verdict I "" "zsh $BK/tools/steps.zsh R    (rollback from backup)"
    exit 1
  fi
  verdict I "zsh $THIS V    (run by Main)" "report $RAW/I.txt (target venv unchanged)"
  ;;

V|done)
  say "$STEP Main (doctor in Harness; isolated CLI/MCP probes under TMPDIR with isolated HOME). Dialog: none."
  rm -f $RAW/V-summary.txt 2>/dev/null
  {
    [[ ${${TMPDIR:-/tmp}:A}/ != ${H:A}/* ]]; ck $? "$STEP TMPDIR ${TMPDIR:-/tmp} is outside the Harness"
    [[ -x $RT/bin/python && -x $RT/bin/graphtraj && -x $RT/bin/graphtraj-mcp ]]; ck $? "$STEP installed CLI and MCP present ($RT)"
    [[ ! -e $RT/bin/agent-runner && ! -L $RT/bin/agent-runner ]]; ck $? "$STEP legacy bin/agent-runner absent ($RT/bin/agent-runner)"

    doc_out=$(cd $H && clean $RT/bin/graphtraj doctor 2>&1)
    doc_rc=$?
    print -r -- "$doc_out" | head -20 | sed 's/^/  doctor: /'
    ck $doc_rc "$STEP graphtraj doctor in $H exits 0"

    VTMP=${${TMPDIR:-/tmp}:A}/adopt-690-V-$(date +%Y%m%dT%H%M%S)-$$
    mkdir -p $VTMP
    trap "rm -rf '$VTMP'" EXIT

    clean $RT/bin/python -I - "$RT/bin/graphtraj" "$RT/bin/graphtraj-mcp" "$VTMP" "$H" "$WT" "$RT" "$RAW/V-summary.txt" "$doc_rc" <<'PYEOF'
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import yaml

cli         = Path(sys.argv[1])
mcp_bin     = Path(sys.argv[2])
root        = Path(sys.argv[3]).resolve()
harness     = Path(sys.argv[4]).resolve()
wt_path     = Path(sys.argv[5]).resolve()
rt_path     = Path(sys.argv[6]).resolve()
summary_out = Path(sys.argv[7])
doc_rc      = int(sys.argv[8])

real_home = Path(os.environ["HOME"]).resolve()
scratch_home = root / "home"
scratch_tmp  = root / "tmp"
empty_proj   = root / "empty-project"
for d in (scratch_home, scratch_tmp, empty_proj):
    d.mkdir(parents=True, exist_ok=True)

facts: list[str] = []


def record_fact(line: str) -> None:
    facts.append(line)
    print(f"  {line}")


def isolated_env(home_dir: Path) -> dict[str, str]:
    resolved_home = home_dir.resolve()
    assert resolved_home != real_home, "Refusing to run verification against real HOME"
    assert resolved_home != Path.home().resolve(), "Refusing to run verification against Path.home()"
    assert str(resolved_home).startswith(str(root) + os.sep), f"Scratch HOME outside root: {resolved_home}"
    return {
        "HOME":        str(resolved_home),
        "USERPROFILE": str(resolved_home),
        "USER":        os.environ.get("USER", "user"),
        "PATH":        os.environ.get("PATH") or "/usr/bin:/bin",
        "TERM":        "xterm",
        "TMPDIR":      str(scratch_tmp),
        "LANG":        "en_US.UTF-8",
    }


iso_env = isolated_env(scratch_home)

# (1) bin/agent-runner absent & no installed dist entry point named agent-runner
legacy_script = rt_path / "bin" / "agent-runner"
assert not legacy_script.exists() and not legacy_script.is_symlink(), f"legacy script present: {legacy_script}"
all_eps = list(metadata.entry_points())
bad_eps = [ep for ep in all_eps if ep.name == "agent-runner"]
assert not bad_eps, f"agent-runner entry point still installed: {bad_eps}"
gt_dist = metadata.distribution("graphtraj")
gt_console = {ep.name for ep in gt_dist.entry_points if ep.group == "console_scripts"}
expected_console = {"graphtraj", "graphtraj-mcp", "graphtraj-session", "graphtraj-tool"}
assert gt_console == expected_console, f"unexpected graphtraj console_scripts: {sorted(gt_console)}"
record_fact(
    "FACT entry-points: bin_agent_runner=absent dist_agent_runner=absent "
    f"console_scripts={','.join(sorted(gt_console))}"
)

# (2) graphtraj doctor in Harness
assert doc_rc == 0, f"graphtraj doctor exited {doc_rc}"
record_fact("FACT doctor: harness_exit=0")

# (3) graphtraj --help lists delivery and contains no agent-runner
root_help = subprocess.run(
    [str(cli), "--help"], cwd=str(empty_proj), env=iso_env, capture_output=True, text=True,
)
assert root_help.returncode == 0, root_help.stderr
root_text = root_help.stdout + root_help.stderr
assert re.search(r"(?m)^\s+delivery\b", root_help.stdout), "delivery missing from graphtraj --help"
assert "agent-runner" not in root_text.lower(), "agent-runner appeared in graphtraj --help"
record_fact("FACT cli-root-help: exit=0 lists_delivery=True contains_agent_runner=False")

# (4) graphtraj delivery --help + all 11 subcommands' --help + --swarm-input
expected_subcommands = (
    "cleanup",
    "continue",
    "decide-result",
    "main",
    "parent-status",
    "recover",
    "replace",
    "reports",
    "retain-evidence",
    "submit-report",
    "submit-result",
)
del_help = subprocess.run(
    [str(cli), "delivery", "--help"], cwd=str(empty_proj), env=iso_env, capture_output=True, text=True,
)
assert del_help.returncode == 0, del_help.stderr
del_text = del_help.stdout + del_help.stderr
assert "--swarm-input" in del_help.stdout, "--swarm-input missing from graphtraj delivery --help"
assert "agent-runner" not in del_text.lower(), "agent-runner appeared in graphtraj delivery --help"
for sub in expected_subcommands:
    assert re.search(rf"(?m)^\s+{re.escape(sub)}\b", del_help.stdout), f"{sub} missing from graphtraj delivery --help"

swarm_help = subprocess.run(
    [str(cli), "delivery", "--swarm-input", "unread.yml", "--help"],
    cwd=str(empty_proj), env=iso_env, capture_output=True, text=True,
)
assert swarm_help.returncode == 0, swarm_help.stderr
assert "agent-runner" not in (swarm_help.stdout + swarm_help.stderr).lower()

for sub in expected_subcommands:
    sub_proc = subprocess.run(
        [str(cli), "delivery", sub, "--help"],
        cwd=str(empty_proj), env=iso_env, capture_output=True, text=True,
    )
    assert sub_proc.returncode == 0, f"graphtraj delivery {sub} --help failed: {sub_proc.stderr}"
    assert "agent-runner" not in (sub_proc.stdout + sub_proc.stderr).lower(), (
        f"agent-runner appeared in graphtraj delivery {sub} --help"
    )

record_fact(
    f"FACT delivery-help: exit=0 swarm_input_opt=True subcommands={len(expected_subcommands)}/11 "
    "all_subcommand_help_exit=0 contains_agent_runner=False"
)

# (5) Falsifiable error paths: RunnerError YAML structure & Click --swarm-input refusal
def assert_runner_error(proc: subprocess.CompletedProcess, *, expected_code: str, extra_keys: set[str] | None = None) -> dict:
    assert proc.returncode == 1, f"expected exit 1, got {proc.returncode}: stdout={proc.stdout!r} stderr={proc.stderr!r}"
    doc = yaml.safe_load(proc.stdout)
    assert isinstance(doc, dict), f"stdout did not parse as YAML mapping: {proc.stdout!r}"
    expected_top = {"error"} | (extra_keys or set())
    assert set(doc) == expected_top, f"unexpected top-level keys: {set(doc)} != {expected_top}"
    err = doc["error"]
    assert isinstance(err, dict) and set(err) == {"code", "message"}, f"unexpected RunnerError shape: {err!r}"
    assert err["code"] == expected_code, f"expected code={expected_code!r}, got {err['code']!r}"
    assert isinstance(err["message"], str) and err["message"].strip(), f"empty error message: {err!r}"
    assert err["message"] in proc.stderr, f"error message not mirrored to stderr: {proc.stderr!r}"
    return doc


# (5a) delivery without --swarm-input
err_no_swarm = subprocess.run(
    [str(cli), "delivery"], cwd=str(empty_proj), env=iso_env, capture_output=True, text=True,
)
assert_runner_error(err_no_swarm, expected_code="invalid-input")

# (5b) delivery reports <bogus-alias> in empty scratch dir (PROJECT_NOT_FOUND -> invalid-config)
err_reports = subprocess.run(
    [str(cli), "delivery", "reports", "bogus-alias-690"],
    cwd=str(empty_proj), env=iso_env, capture_output=True, text=True,
)
assert_runner_error(err_reports, expected_code="invalid-config")

# (5c) delivery continue with invalid task_id & empty caused_by_event_ids -> projection.py delivery RunnerError branch
err_continue = subprocess.run(
    [str(cli), "delivery", "continue", "--task-id", "bad id", "--caused-by-event-ids", "[]"],
    cwd=str(empty_proj), env=iso_env, capture_output=True, text=True,
)
doc_continue = assert_runner_error(err_continue, expected_code="invalid-input", extra_keys={"task_id"})
assert doc_continue["task_id"] == "bad id"

# (5d) delivery --swarm-input <missing-file> -> Click BadParameter (exit 2)
missing_yaml = empty_proj / "does-not-exist.yml"
err_missing = subprocess.run(
    [str(cli), "delivery", "--swarm-input", str(missing_yaml)],
    cwd=str(empty_proj), env=iso_env, capture_output=True, text=True,
)
assert err_missing.returncode == 2, f"expected exit 2 for missing --swarm-input, got {err_missing.returncode}"
assert "--swarm-input" in err_missing.stderr, err_missing.stderr

record_fact(
    "FACT delivery-error-paths: no_swarm=exit1(invalid-input) reports_empty_dir=exit1(invalid-config) "
    "continue_projection=exit1(invalid-input) missing_swarm_file=exit2(BadParameter)"
)

# (6) graphtraj runtimes --help and graphtraj uninstall --help exit 0
for sibling in ("runtimes", "uninstall"):
    sib_proc = subprocess.run(
        [str(cli), sibling, "--help"], cwd=str(empty_proj), env=iso_env, capture_output=True, text=True,
    )
    assert sib_proc.returncode == 0, f"graphtraj {sibling} --help failed: {sib_proc.stderr}"
    assert "agent-runner" not in (sib_proc.stdout + sib_proc.stderr).lower()
record_fact("FACT sibling-cli-help: runtimes_exit=0 uninstall_exit=0 contains_agent_runner=False")

# (7) installed graphtraj-mcp JSON-RPC tools/list + tasks discover/describe
mcp_payload = "\n".join([
    json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}}}),
    json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
    json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}),
    json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
        "name": "tasks", "arguments": {"action": "discover"},
    }}),
    json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {
        "name": "tasks", "arguments": {"action": "describe", "feature": "swarm"},
    }}),
]) + "\n"

mcp_proc = subprocess.run(
    [str(mcp_bin)],
    cwd=str(empty_proj),
    env=iso_env,
    input=mcp_payload,
    capture_output=True,
    text=True,
    check=True,
)
mcp_raw = mcp_proc.stdout + mcp_proc.stderr
assert "agent-runner" not in mcp_raw.lower(), "agent-runner appeared in graphtraj-mcp output"

replies = {msg["id"]: msg for msg in (json.loads(line) for line in mcp_proc.stdout.splitlines() if line.strip()) if "id" in msg}
listed_tools = replies[2]["result"]["tools"]
tool_names = {tool["name"] for tool in listed_tools}
assert {"tasks", "subagents"} <= tool_names, tool_names

disc_res = replies[3]["result"]
assert disc_res["isError"] is False, disc_res
disc_features = {item["feature"]: item["description"] for item in disc_res["structuredContent"]["features"]}
delivery_ref_features = ("swarm", "continue", "approved_recovery", "submit_result", "decide_result", "main")
for feat in delivery_ref_features:
    assert feat in disc_features, f"{feat} missing from tasks discover"
    assert "graphtraj delivery" in disc_features[feat], f"{feat} description missing graphtraj delivery: {disc_features[feat]!r}"

desc_res = replies[4]["result"]
assert desc_res["isError"] is False, desc_res
desc_doc = desc_res["structuredContent"]
assert "graphtraj delivery --swarm-input" in desc_doc["description"], desc_doc["description"]
manual_path = Path(desc_doc["manual_ref"])
assert manual_path.is_file(), f"manual_ref unreadable: {manual_path}"
assert "agent-runner" not in manual_path.read_text(encoding="utf-8").lower()

record_fact(
    f"FACT mcp-tasks: tools={','.join(sorted(tool_names))} "
    f"discover_delivery_refs={len(delivery_ref_features)}/{len(delivery_ref_features)} "
    "describe_swarm_ref=True contains_agent_runner=False"
)

# Write scrubbed summary for retention.
replacements = sorted(
    [
        (str(root), "<scratch>"),
        (str(wt_path), "<Worktree>"),
        (str(rt_path), "<venv-runtime>"),
        (str(harness), "<Harness>"),
        (str(real_home), "<HOME>"),
    ],
    key=lambda pair: len(pair[0]),
    reverse=True,
)
user_path_re = re.compile("/" + "Users" + r"/[^/\s]+")


def scrub(text: str) -> str:
    for old, new in replacements:
        if old:
            text = text.replace(old, new)
    return user_path_re.sub("<HOME>", text)


summary_lines = [
    "Task 690 V verification summary (scrubbed)",
    "CLI: <venv-runtime>/bin/graphtraj | MCP: <venv-runtime>/bin/graphtraj-mcp",
    *facts,
]
scrubbed = scrub("\n".join(summary_lines) + "\n")
summary_out.parent.mkdir(parents=True, exist_ok=True)
summary_out.write_text(scrubbed, encoding="utf-8")
print("\n--- scrubbed summary ---")
print(scrubbed, end="")
PYEOF
    ck $? "$STEP installed graphtraj delivery CLI, RunnerError projection, and MCP tasks passed in isolated scratch TMPDIR"
    [[ -s $RAW/V-summary.txt ]]; ck $? "$STEP scrubbed summary retained at $RAW/V-summary.txt"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $RAW/$STEP.txt
  settle $RAW/$STEP.txt
  verdict $STEP "none: Task 690 adoption verified (summary: $RAW/V-summary.txt; backup kept at $BK; rollback: zsh $BK/tools/steps.zsh R)" "zsh $BK/tools/steps.zsh R    (if rollback is needed; inspect $RAW/$STEP.txt)"
  ;;

R)
  say "R THE USER (normal Terminal, no host using .venv-runtime). Dialog: none."
  {
    [[ -e $BK/COMPLETE ]] || { print -r -- "STOP: no complete backup at $BK"; exit 1; }
    KEEP=$BK/after-install-$(date +%Y%m%dT%H%M%S)
    mkdir -p $KEEP
    mv $RT $KEEP/venv && cp -Rp $BK/venv $RT && diff -rq $BK/venv $RT > /dev/null
    ck $? "R target venv restored from $BK/venv"
    if [[ -e $BK/venv/bin/agent-runner || -L $BK/venv/bin/agent-runner ]]; then
      [[ -e $RT/bin/agent-runner || -L $RT/bin/agent-runner ]]
      ck $? "R legacy bin/agent-runner restored (existed in backup)"
    else
      [[ ! -e $RT/bin/agent-runner && ! -L $RT/bin/agent-runner ]]
      ck $? "R legacy bin/agent-runner remains absent (not in backup)"
    fi
    print -r -- "  restored: $(prod_versions) | ${(j. | .)${(f)$(<$BK/versions.txt)}}"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $BK/R.txt
  settle $BK/R.txt
  verdict R "none: rollback complete (replaced venv kept at $BK/after-install-*)" "inspect $BK/R.txt and restore $BK/venv manually"
  ;;

*)
  print -r -- "usage: zsh $THIS <00|W|I|V|done|R>"
  exit 2
  ;;
esac
