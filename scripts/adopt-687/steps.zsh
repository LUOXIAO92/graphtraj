#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 687 adoption steps: upgrade <Harness>/.venv-runtime to this Worktree's
# committed GraphTraj wheel (keeping graftling 0.14.0 unchanged, with a complete
# backup for rollback), then verify the installed public `graphtraj runtimes`,
# MCP `project_runtimes`, and `graphtraj uninstall` commands against an isolated
# scratch HOME / gemini config dir / projects under TMPDIR only (never real HOME).
#
# Run one step at a time:  zsh <this file> <00|W|I|V|done|R>
#   00     Main, read only. Dialog: none. Checks Worktree clean, TARGET=HEAD,
#          TMPDIR outside Harness, RT has python+graphtraj+graphtraj-mcp,
#          graftling == 0.14.0 in RT, no existing backup.
#   W      Main. Dialog: none. Exports `git archive TARGET`, builds GraphTraj
#          wheel into <Harness>/tmp/687/wheels (SHA256SUMS + COMMIT), validates
#          metadata, `pip check`, and `graphtraj --help` (runtimes + uninstall)
#          in an isolated scratch venv under TMPDIR. Never touches RT.
#   I      THE USER (normal Terminal, no host using .venv-runtime). Dialog: none.
#          Refuses if backup exists, Worktree dirty, or wheel/COMMIT != TARGET.
#          Backs up RT to <Harness>/tmp/687/backup, installs wheel with
#          --force-reinstall --no-deps --no-index, verifies pip check,
#          `graphtraj doctor` in <Harness>, help exits 0, graftling == 0.14.0.
#          Never touches prior backups (662, 676, 680, 686).
#   V|done Main (after I), isolated scratch under TMPDIR only. Dialog: none.
#          Falsifiable end-to-end verification of installed `graphtraj runtimes`,
#          MCP `project_runtimes`, and `graphtraj uninstall`; writes scrubbed
#          summary to <Harness>/tmp/687/raw/V-summary.txt.
#   R      THE USER (normal Terminal, no host using .venv-runtime). Dialog: none.
#          Restores RT from backup (moving replaced venv to backup/after-install-<ts>).
#
# Rehearsal overrides (Engineer only; Main/user leave unset):
#   ADOPT687_H, ADOPT687_WT, ADOPT687_RT, ADOPT687_SCR, ADOPT687_BUILD_PYTHON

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
  SCR0=$H0/tmp/687
fi

H=${ADOPT687_H:-$H0}
WT=${ADOPT687_WT:-$WT0}
RT=${ADOPT687_RT:-$RT0}
SCR=${ADOPT687_SCR:-$SCR0}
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
    print -r -- "CHECK 687 $2: PASS${3:+ ($3)}"
  else
    print -r -- "CHECK 687 $2: FAIL${3:+ ($3)}"
    OK=0
  fi
}

verdict() {
  if (( OK )); then
    mkdir -p $RAW 2>/dev/null
    touch $RAW/$1.ok
    print -r -- ""
    print -r -- "VERDICT 687 $1: PASS"
    next "$2"
    return 0
  fi
  print -r -- ""
  print -r -- "VERDICT 687 $1: FAIL (see the FAIL and STOP lines)"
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
  if [[ -n ${ADOPT687_BUILD_PYTHON:-} ]]; then
    print -r -- $ADOPT687_BUILD_PYTHON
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

    WTMP=${${TMPDIR:-/tmp}:A}/adopt-687-W-$(date +%Y%m%dT%H%M%S)-$$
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
    [[ $help_rc == 0 ]] && print -r -- "$help_out" | grep -qE '(^|[[:space:]])runtimes([[:space:]]|$)' && print -r -- "$help_out" | grep -qE '(^|[[:space:]])uninstall([[:space:]]|$)'
    ck $? "W scratch venv graphtraj --help lists runtimes and uninstall"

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
    print -r -- "before: $(prod_versions)" > $BK/versions.txt

    cp -Rp $RT $BK/venv && diff -rq $RT $BK/venv > /dev/null
    ck $? "I backup venv copied and verified at $BK/venv"
    (( OK )) || { print -r -- "STOP: backup failed; target venv untouched"; exit 1; }
    touch $BK/COMPLETE $RAW/I.started

    clean $RT/bin/python -m pip install --force-reinstall --no-deps --no-index --disable-pip-version-check --no-cache-dir -q $WHL[1]
    ck $? "I installed ${WHL[1]:t} with --force-reinstall --no-deps --no-index into $RT"

    pc=$(clean $RT/bin/python -m pip check --disable-pip-version-check 2>&1)
    ck $? "I pip check" "${pc[1,120]}"

    doc_out=$(cd $H && clean $RT/bin/graphtraj doctor 2>&1)
    doc_rc=$?
    print -r -- "$doc_out" | head -20 | sed 's/^/  doctor: /'
    ck $doc_rc "I graphtraj doctor in $H exits 0"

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
  say "$STEP Main (isolated scratch under TMPDIR only; real HOME and production project untouched). Dialog: none."
  {
    [[ ${${TMPDIR:-/tmp}:A}/ != ${H:A}/* ]]; ck $? "$STEP TMPDIR ${TMPDIR:-/tmp} is outside the Harness"
    [[ -x $RT/bin/python && -x $RT/bin/graphtraj && -x $RT/bin/graphtraj-mcp ]]; ck $? "$STEP installed CLI and MCP present ($RT)"

    VTMP=${${TMPDIR:-/tmp}:A}/adopt-687-V-$(date +%Y%m%dT%H%M%S)-$$
    mkdir -p $VTMP
    trap "rm -rf '$VTMP'" EXIT

    clean $RT/bin/python - "$RT/bin/python" "$RT/bin/graphtraj" "$RT/bin/graphtraj-mcp" "$VTMP" "$H" "$WT" "$RT" "$RAW/V-summary.txt" <<'PYEOF'
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import yaml

from graftling import worker_connection
from graftling.antigravity import sidecar_id
from graftling.claude import claim_channel

rt_py   = Path(sys.argv[1])
cli     = Path(sys.argv[2])
mcp_bin = Path(sys.argv[3])
root    = Path(sys.argv[4]).resolve()
harness = Path(sys.argv[5]).resolve()
wt_path = Path(sys.argv[6]).resolve()
rt_path = Path(sys.argv[7]).resolve()
summary_out = Path(sys.argv[8])

real_home = Path(os.environ["HOME"]).resolve()
scratch_tmp = root / "tmp"
scratch_tmp.mkdir(parents=True, exist_ok=True)

facts: list[str] = []


def record_fact(line: str) -> None:
    facts.append(line)
    print(f"  {line}")


fake_bin = root / "bin"


def isolated_env(home_dir: Path) -> dict[str, str]:
    resolved_home = home_dir.resolve()
    assert resolved_home != real_home, "Refusing to run verification against real HOME"
    assert resolved_home != Path.home().resolve(), "Refusing to run verification against Path.home()"
    assert str(resolved_home).startswith(str(root) + os.sep), f"Scratch HOME outside root: {resolved_home}"
    base_path = os.environ.get("PATH") or "/usr/bin:/bin"
    return {
        "HOME":        str(resolved_home),
        "USERPROFILE": str(resolved_home),
        "USER":        os.environ.get("USER", "user"),
        "PATH":        f"{fake_bin}{os.pathsep}{base_path}",
        "TERM":        "xterm",
        "TMPDIR":      str(scratch_tmp),
        "LANG":        "en_US.UTF-8",
    }


def snapshot(tree_root: Path) -> list[tuple[str, str, int | None, int | None, str | None]]:
    """Capture every entry's path, kind, size, mtime_ns, and content digest/link target."""
    if not tree_root.exists():
        return []
    entries: list[tuple[str, str, int | None, int | None, str | None]] = []
    for path in sorted(tree_root.rglob("*")):
        rel = path.relative_to(tree_root).as_posix()
        st  = path.lstat()
        if stat.S_ISLNK(st.st_mode):
            entries.append((rel, "link", None, st.st_mtime_ns, os.readlink(path)))
        elif stat.S_ISDIR(st.st_mode):
            entries.append((rel, "dir", None, st.st_mtime_ns, None))
        else:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            entries.append((rel, "file", st.st_size, st.st_mtime_ns, digest))
    return entries


def make_executable(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


fake_claude = make_executable(root / "bin" / "claude")

# =====================================================================
# PART 1: graphtraj runtimes + MCP project_runtimes
# =====================================================================
rt_area  = root / "runtimes-check"
rt_home  = rt_area / "home"
rt_gem   = rt_home / ".gemini" / "config"
rt_empty = rt_area / "empty-project"
rt_cfg   = rt_area / "configured-project"
rt_home.mkdir(parents=True)
rt_empty.mkdir(parents=True)
rt_cfg.mkdir(parents=True)

rt_env = isolated_env(rt_home)
runtimes_zero_write_runs = 0


def run_runtimes(project: Path, *, check_zero_writes: bool = True) -> tuple[dict, str]:
    global runtimes_zero_write_runs
    before = snapshot(rt_area) if check_zero_writes else None
    done = subprocess.run(
        [str(cli), "runtimes", "--project", str(project)],
        env=rt_env,
        capture_output=True,
        text=True,
        check=True,
    )
    if check_zero_writes:
        assert snapshot(rt_area) == before, f"graphtraj runtimes modified disk for {project}"
        runtimes_zero_write_runs += 1
    return yaml.safe_load(done.stdout), done.stdout + done.stderr


# (a) Empty uninitialized directory
doc_empty, _ = run_runtimes(rt_empty)
expected_runtimes = ["antigravity", "claude", "codex", "dsh", "pi"]
assert list(doc_empty["runtimes"]) == expected_runtimes, list(doc_empty["runtimes"])
assert doc_empty["project"]["initialized"] is False
assert doc_empty["project"]["path"] == str(rt_empty.resolve())
assert str(rt_empty.resolve()) in (doc_empty["project"]["setup_command"] or "")
assert str(rt_empty.resolve()) in doc_empty["runtimes"]["antigravity"]["setup_guide"]["command"]
assert str(rt_empty.resolve()) in doc_empty["runtimes"]["claude"]["setup_guide"]["command"]
assert str(rt_empty.resolve()) in doc_empty["runtimes"]["codex"]["setup_guide"]["config_toml_snippet"]
assert str(rt_empty.resolve()) in doc_empty["runtimes"]["dsh"]["setup_guide"]["patch_command"]
assert "extension.mjs" in doc_empty["runtimes"]["pi"]["setup_guide"]["command"]
record_fact(
    "FACT runtimes-empty: exit=0 runtimes=5(antigravity,claude,codex,dsh,pi) "
    "initialized=False setup_guide=bound_to_project"
)

# (b) Configured project seeded via installed antigravity + claude `configuration --write`
subprocess.run(
    [
        str(rt_py), "-m", "graphtraj.runtimes.antigravity.host",
        "configuration", "--project", str(rt_cfg),
        "--gemini-config-dir", str(rt_gem), "--write",
    ],
    env=rt_env, capture_output=True, text=True, check=True,
)
subprocess.run(
    [
        str(rt_py), "-m", "graphtraj.runtimes.claude.host",
        "configuration", "--project", str(rt_cfg),
        "--claude", str(fake_claude), "--write",
    ],
    env=rt_env, capture_output=True, text=True, check=True,
)
doc_cfg, _ = run_runtimes(rt_cfg)
ag_int = doc_cfg["runtimes"]["antigravity"]["project_integration"]
cl_int = doc_cfg["runtimes"]["claude"]["project_integration"]
assert ag_int["integrated"] is True and ag_int["warnings"] == [], ag_int
assert ag_int["sidecar"]["enabled_in_config"] is True, ag_int["sidecar"]
assert cl_int["integrated"] is True and cl_int["warnings"] == [], cl_int
record_fact(
    "FACT runtimes-configured: antigravity.integrated=True sidecar.enabled=True "
    "claude.integrated=True warnings=0"
)

# (c) Stale interpreter detection
stale_py = "/nonexistent-adopt-687-stale/bin/python"
ag_mcp_file = rt_cfg / ".agents" / "plugins" / "graphtraj" / "mcp_config.json"
ag_mcp = json.loads(ag_mcp_file.read_text(encoding="utf-8"))
ag_mcp["mcpServers"]["graphtraj"]["command"] = stale_py
write_json(ag_mcp_file, ag_mcp)

cl_mcp_file = rt_cfg / ".mcp.json"
cl_mcp = json.loads(cl_mcp_file.read_text(encoding="utf-8"))
cl_mcp["mcpServers"]["graphtraj"]["command"] = stale_py
write_json(cl_mcp_file, cl_mcp)

doc_stale, _ = run_runtimes(rt_cfg)
ag_stale = doc_stale["runtimes"]["antigravity"]["project_integration"]
cl_stale = doc_stale["runtimes"]["claude"]["project_integration"]
assert ag_stale["integrated"] is False
assert ag_stale["files"]["mcp_config_json"]["python"]["stale"] is True
assert ag_stale["warnings"]
assert cl_stale["integrated"] is False
assert cl_stale["files"]["mcp_json"]["python"]["stale"] is True
assert cl_stale["warnings"]
record_fact(
    "FACT runtimes-stale: antigravity.stale=True claude.stale=True "
    f"warnings_count={len(ag_stale['warnings']) + len(cl_stale['warnings'])}"
)

# (e) Zero credential reads (canary + atime probe + mode-000 stat proof)
canary = "CANARY_687_NO_READ_" + os.urandom(8).hex()
atime_probe = root / "atime_probe.txt"
atime_probe.write_text("probe\n", encoding="utf-8")
probe_st = atime_probe.stat()
os.utime(atime_probe, ns=(probe_st.st_atime_ns - 3600_000_000_000, probe_st.st_mtime_ns))
probe_before_ns = atime_probe.stat().st_atime_ns
_ = atime_probe.read_text(encoding="utf-8")
atime_reliable = atime_probe.stat().st_atime_ns > probe_before_ns

cred_files = [
    rt_home / ".codex" / "auth.json",
    rt_home / ".claude" / ".credentials.json",
    rt_home / ".claude.json",
    rt_home / ".pi" / "agent" / "auth.json",
    rt_home / ".dsh" / ".credentials.yaml",
]
for cf in cred_files:
    cf.parent.mkdir(parents=True, exist_ok=True)
    cf.write_text(canary + "\n", encoding="utf-8")

# Snapshot first (which reads file bytes), then backdate atime while preserving exact mtime_ns.
snap_before_cred = snapshot(rt_area)
cred_atimes_before: dict[Path, int] = {}
for cf in cred_files:
    st = cf.stat()
    os.utime(cf, ns=(st.st_atime_ns - 3600_000_000_000, st.st_mtime_ns))
    cred_atimes_before[cf] = cf.stat().st_atime_ns

cred_proc = subprocess.run(
    [str(cli), "runtimes", "--project", str(rt_empty)],
    env=rt_env,
    capture_output=True,
    text=True,
    check=True,
)
raw_cred_out = cred_proc.stdout + cred_proc.stderr
doc_cred = yaml.safe_load(cred_proc.stdout)
assert canary not in raw_cred_out, "Canary token leaked in graphtraj runtimes output!"
assert doc_cred["runtimes"]["codex"]["machine"]["login_detected"] is True
assert doc_cred["runtimes"]["claude"]["machine"]["login_detected"] is True
assert doc_cred["runtimes"]["pi"]["machine"]["login_detected"] is True
assert doc_cred["runtimes"]["antigravity"]["machine"]["login_detected"] == "managed_by_client"
assert doc_cred["runtimes"]["dsh"]["machine"]["login_detected"] == "managed_by_client"

# Check atimes BEFORE running the post-run snapshot (which reads file bytes).
if atime_reliable:
    for cf in cred_files:
        assert cf.stat().st_atime_ns == cred_atimes_before[cf], f"atime changed on {cf}"
    atime_note = "atime_unchanged_verified"
else:
    atime_note = "atime_not_updated_by_filesystem(honest_skip)"

assert snapshot(rt_area) == snap_before_cred, "graphtraj runtimes modified disk during credential check"
runtimes_zero_write_runs += 1

# Mode-000 check: OS refuses open() for non-root; stat() still detects login marker.
codex_auth = rt_home / ".codex" / "auth.json"
codex_auth.chmod(0o000)
try:
    doc_m0, raw_m0 = run_runtimes(rt_empty, check_zero_writes=False)
    assert canary not in raw_m0
    assert doc_m0["runtimes"]["codex"]["machine"]["login_detected"] is True
finally:
    codex_auth.chmod(0o600)

record_fact(
    "FACT runtimes-zero-credential-reads: canary_leaked=False "
    f"login_detected=codex,claude,pi mode000_stat_ok=True atime={atime_note}"
)

# (f) MCP project_runtimes through installed graphtraj-mcp
mcp_payload = "\n".join([
    json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}}}),
    json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
    json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
        "name": "tasks",
        "arguments": {"action": "execute", "feature": "project_runtimes", "arguments": {}},
    }}),
]) + "\n"

before_mcp = snapshot(rt_area)
mcp_proc = subprocess.run(
    [str(mcp_bin)],
    cwd=str(rt_cfg),
    env=rt_env,
    input=mcp_payload,
    capture_output=True,
    text=True,
    check=True,
)
assert snapshot(rt_area) == before_mcp, "MCP project_runtimes modified disk!"
runtimes_zero_write_runs += 1
assert canary not in (mcp_proc.stdout + mcp_proc.stderr), "Canary token leaked in MCP output!"

mcp_lines = [line for line in mcp_proc.stdout.splitlines() if line.strip()]
mcp_reply = json.loads(mcp_lines[-1])["result"]
assert mcp_reply["isError"] is False, mcp_reply
mcp_doc = mcp_reply["structuredContent"]
cli_cfg_now, _ = run_runtimes(rt_cfg)
assert mcp_doc["project"]["path"] == cli_cfg_now["project"]["path"] == str(rt_cfg.resolve())
assert list(mcp_doc["runtimes"]) == expected_runtimes
assert mcp_doc == cli_cfg_now
record_fact(
    "FACT runtimes-mcp: feature=project_runtimes isError=False "
    "cli_parity=True runtimes=5 canary_leaked=False"
)

# (d) Zero disk writes summary across all runtimes runs
record_fact(
    f"FACT runtimes-zero-writes: runs={runtimes_zero_write_runs} "
    "byte_and_mtime_snapshot_identical=True"
)

# =====================================================================
# PART 2: graphtraj uninstall
# =====================================================================
u_area  = root / "uninstall-check"
u_home  = u_area / "home"
u_gem   = u_home / ".gemini" / "config"
u_proj  = u_area / "project-existing"
u_proj2 = u_area / "project-keep"
u_gone1 = u_area / "project-deleted-direct"
u_gone2 = u_area / "project-deleted-orphan"
for d in (u_home, u_gem, u_proj, u_proj2, u_gone1, u_gone2):
    d.mkdir(parents=True)

u_env = isolated_env(u_home)

# Project state directory (.graphtraj/) that uninstall must preserve intact.
(u_proj / ".graphtraj" / "state").mkdir(parents=True)
(u_proj / ".graphtraj" / "config.yml").write_text("version: 1\n", encoding="utf-8")
(u_proj / ".graphtraj" / "state" / "worldline.jsonl").write_text('{"event":"init"}\n', encoding="utf-8")

# User settings and non-GraphTraj sidecar in scratch ~/.gemini/config.
write_json(u_gem / "config.json", {
    "theme":    "dark",
    "sidecars": {"keep-me": {"enabled": True}},
})
write_json(u_gem / "sidecars" / "keep-me" / "sidecar.json", {"command": "user-tool"})

# User sibling keys in .mcp.json and .claude/settings.local.json.
write_json(u_proj / ".mcp.json", {
    "topKeep":    True,
    "mcpServers": {"other-mcp": {"command": "other", "args": ["serve"]}},
})
write_json(u_proj / ".claude" / "settings.local.json", {
    "env":   {"USER_KEEP": "1"},
    "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo user-stop"}]}]},
})

# Seed GraphTraj integrations via installed CLI host commands.
for target_dir in (u_proj, u_proj2, u_gone1, u_gone2):
    subprocess.run(
        [
            str(rt_py), "-m", "graphtraj.runtimes.antigravity.host",
            "configuration", "--project", str(target_dir),
            "--gemini-config-dir", str(u_gem), "--write",
        ],
        env=u_env, capture_output=True, text=True, check=True,
    )
subprocess.run(
    [
        str(rt_py), "-m", "graphtraj.runtimes.claude.host",
        "configuration", "--project", str(u_proj),
        "--claude", str(fake_claude), "--write",
    ],
    env=u_env, capture_output=True, text=True, check=True,
)

# Seed ~/.graphtraj/ connections, projects.json, and usage-history caches.
(u_home / ".graphtraj" / "usage-history").mkdir(parents=True)
(u_home / ".graphtraj" / "connections.yml").write_text("version: 1\n", encoding="utf-8")
write_json(u_home / ".graphtraj" / "projects.json", {
    "projects": [
        {"id": "p-existing", "root": str(u_proj.resolve())},
        {"id": "p-keep",     "root": str(u_proj2.resolve())},
        {"id": "p-gone1",    "root": str(u_gone1.resolve())},
        {"id": "p-gone2",    "root": str(u_gone2.resolve())},
    ],
    "selected": "p-existing",
})


def seed_caches(pid: str) -> list[Path]:
    digest = hashlib.sha256(pid.encode("utf-8")).hexdigest()
    out = [
        u_home / ".graphtraj" / "usage-history" / f"{digest}{sfx}"
        for sfx in (".json", ".jsonl", ".jsonl.interrupted")
    ]
    for p in out:
        p.write_text("{}\n", encoding="utf-8")
    return out


caches = {pid: seed_caches(pid) for pid in ("p-existing", "p-keep", "p-gone1", "p-gone2")}

# Seed all 4 required user-authored config reminder files.
reminder_contents = {
    u_home / ".codex" / "config.toml":    f'[mcp_servers.graphtraj]\ncommand = "graphtraj-mcp"\ncwd = "{u_proj.resolve()}"\n',
    u_home / ".codex" / "hooks.json":     '{"Stop": [{"command": "python -m graphtraj.runtimes.codex.stop_hook"}]}\n',
    u_home / ".claude" / "settings.json": '{"hooks": {"Stop": [{"command": "graphtraj stop_hook"}]}}\n',
    u_proj / ".codex" / "config.toml":    '[mcp_servers.graphtraj]\ncommand = "graphtraj-mcp"\n',
}
for rpath, rtext in reminder_contents.items():
    rpath.parent.mkdir(parents=True, exist_ok=True)
    rpath.write_text(rtext, encoding="utf-8")
reminder_bytes = {p: p.read_bytes() for p in reminder_contents}


def assert_reminders_unchanged() -> None:
    for rpath, orig in reminder_bytes.items():
        assert rpath.read_bytes() == orig, f"User-authored reminder file modified: {rpath}"


# Delete u_gone1 and u_gone2 from disk to simulate removed projects.
u_gone1_resolved = u_gone1.resolve()
u_gone2_resolved = u_gone2.resolve()
u_proj_resolved  = u_proj.resolve()
u_proj2_resolved = u_proj2.resolve()
shutil.rmtree(u_gone1)
shutil.rmtree(u_gone2)


def run_uninstall(*args: str, expect_ok: bool = True) -> subprocess.CompletedProcess:
    cmd = [
        str(cli), "uninstall",
        "--home", str(u_home),
        "--gemini-config-dir", str(u_gem),
        *args,
    ]
    done = subprocess.run(cmd, env=u_env, capture_output=True, text=True)
    if expect_ok:
        assert done.returncode == 0, f"uninstall failed ({done.returncode}): {done.stderr}"
    else:
        assert done.returncode != 0, f"expected uninstall refusal, got exit 0: {done.stdout}"
    return done


# 1. Preview zero-write
snap_before_prev = snapshot(u_area)
prev_doc = yaml.safe_load(run_uninstall("--project", str(u_proj)).stdout)
assert prev_doc["mode"] == "project" and prev_doc["applied"] is False and prev_doc["blocked"] is False
assert prev_doc["delete_paths"] and prev_doc["config_updates"]
assert {item["path"] for item in prev_doc["reminders"]} == {str(p) for p in reminder_contents}
assert snapshot(u_area) == snap_before_prev
record_fact("FACT uninstall-preview: exit=0 applied=False zero_writes=True reminders=4")

# 2. Live-host refusal (real active Antigravity host channel)
live_dir  = u_proj / ".graphtraj" / "antigravity-host" / "live"
live_file = live_dir / "channel.json"
live_dir.mkdir(parents=True, exist_ok=True)
with worker_connection(live_dir, lambda req: req) as address:
    claim_channel(live_file, {"host": "antigravity", "parent": os.getpid(), "address": address})
    snap_live = snapshot(u_area)
    live_prev = yaml.safe_load(run_uninstall("--project", str(u_proj)).stdout)
    assert live_prev["blocked"] is True and live_prev["live_processes"]
    live_ref = run_uninstall("--project", str(u_proj), "--yes", expect_ok=False)
    assert snapshot(u_area) == snap_live
    assert_reminders_unchanged()
shutil.rmtree(live_dir)
record_fact(
    f"FACT uninstall-live-host-refusal: preview.blocked=True yes_exit={live_ref.returncode} "
    "zero_writes=True"
)

# 3. Malformed JSON refusal (.mcp.json)
mcp_path = u_proj / ".mcp.json"
orig_mcp_bytes = mcp_path.read_bytes()
corrupt_bytes = b"{not valid json"
mcp_path.write_bytes(corrupt_bytes)
snap_corrupt = snapshot(u_area)
bad_ref = run_uninstall("--project", str(u_proj), "--yes", expect_ok=False)
assert str(mcp_path) in bad_ref.stderr
assert mcp_path.read_bytes() == corrupt_bytes
assert snapshot(u_area) == snap_corrupt
assert_reminders_unchanged()
mcp_path.write_bytes(orig_mcp_bytes)
record_fact(
    f"FACT uninstall-malformed-json-refusal: exit={bad_ref.returncode} "
    "file_named_in_stderr=True bytes_unchanged=True zero_writes=True"
)

# 4. --project --yes on existing dir
gt_before = snapshot(u_proj / ".graphtraj")
proj_doc = yaml.safe_load(run_uninstall("--project", str(u_proj), "--yes").stdout)
assert proj_doc["mode"] == "project" and proj_doc["applied"] is True and proj_doc["blocked"] is False
assert not (u_proj / ".agents").exists()
assert not (u_proj / ".claude" / "skills").exists()
assert snapshot(u_proj / ".graphtraj") == gt_before
assert json.loads(mcp_path.read_text(encoding="utf-8")) == {
    "topKeep":    True,
    "mcpServers": {"other-mcp": {"command": "other", "args": ["serve"]}},
}
assert json.loads((u_proj / ".claude" / "settings.local.json").read_text(encoding="utf-8")) == {
    "env":   {"USER_KEEP": "1"},
    "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo user-stop"}]}]},
}
gem_after_proj = json.loads((u_gem / "config.json").read_text(encoding="utf-8"))
assert gem_after_proj["theme"] == "dark" and "keep-me" in gem_after_proj["sidecars"]
assert sidecar_id("graphtraj", u_proj_resolved) not in gem_after_proj["sidecars"]
assert not (u_gem / "sidecars" / sidecar_id("graphtraj", u_proj_resolved)).exists()
assert all(not p.exists() for p in caches["p-existing"])
assert {item["path"] for item in proj_doc["reminders"]} == {str(p) for p in reminder_contents}
assert_reminders_unchanged()
record_fact(
    "FACT uninstall-project-existing: exit=0 applied=True dot_graphtraj_preserved=True "
    "sibling_keys_preserved=True reminders=4"
)

# 5. Second --project --yes idempotency
again_doc = yaml.safe_load(run_uninstall("--project", str(u_proj), "--yes").stdout)
assert again_doc["applied"] is True
assert again_doc["delete_paths"] == [] and again_doc["config_updates"] == []
assert_reminders_unchanged()
record_fact("FACT uninstall-idempotent: second_yes_exit=0 delete_paths=0 config_updates=0")

# 6. --project --yes on already-deleted dir (u_gone1)
del_doc = yaml.safe_load(run_uninstall("--project", str(u_gone1), "--yes").stdout)
assert del_doc["mode"] == "project" and del_doc["applied"] is True
assert not (u_gem / "sidecars" / sidecar_id("graphtraj", u_gone1_resolved)).exists()
assert all(not p.exists() for p in caches["p-gone1"])
proj_idx = json.loads((u_home / ".graphtraj" / "projects.json").read_text(encoding="utf-8"))
assert [item["id"] for item in proj_idx["projects"]] == ["p-keep", "p-gone2"]
assert_reminders_unchanged()
record_fact("FACT uninstall-project-deleted: exit=0 applied=True sidecar_index_cache_cleaned=True")

# 7. --orphans --yes (cleans u_gone2, keeps existing u_proj2)
orph_doc = yaml.safe_load(run_uninstall("--orphans", "--yes").stdout)
assert orph_doc["mode"] == "orphans" and orph_doc["applied"] is True
assert not (u_gem / "sidecars" / sidecar_id("graphtraj", u_gone2_resolved)).exists()
assert all(not p.exists() for p in caches["p-gone2"])
assert (u_gem / "sidecars" / sidecar_id("graphtraj", u_proj2_resolved) / "sidecar.json").is_file()
assert all(p.is_file() for p in caches["p-keep"])
proj_idx2 = json.loads((u_home / ".graphtraj" / "projects.json").read_text(encoding="utf-8"))
assert [item["id"] for item in proj_idx2["projects"]] == ["p-keep"]
assert_reminders_unchanged()
record_fact("FACT uninstall-orphans: exit=0 applied=True orphan_cleaned=True live_project_preserved=True")

# 8. --global --yes (removes ~/.graphtraj and all graphtraj-* sidecars, keeps keep-me and reminders)
glob_doc = yaml.safe_load(run_uninstall("--global", "--yes").stdout)
assert glob_doc["mode"] == "global" and glob_doc["applied"] is True
assert not (u_home / ".graphtraj").exists()
assert not any(p.name.startswith("graphtraj-") for p in (u_gem / "sidecars").iterdir())
assert (u_gem / "sidecars" / "keep-me" / "sidecar.json").is_file()
assert json.loads((u_gem / "config.json").read_text(encoding="utf-8")) == {
    "theme":    "dark",
    "sidecars": {"keep-me": {"enabled": True}},
}
global_expected_reminders = {
    str(u_home / ".codex" / "config.toml"),
    str(u_home / ".codex" / "hooks.json"),
    str(u_home / ".claude" / "settings.json"),
}
assert {item["path"] for item in glob_doc["reminders"]} == global_expected_reminders
assert_reminders_unchanged()

glob_again = yaml.safe_load(run_uninstall("--global", "--yes").stdout)
assert glob_again["applied"] is True
assert glob_again["delete_paths"] == [] and glob_again["config_updates"] == []
assert_reminders_unchanged()
record_fact(
    "FACT uninstall-global: exit=0 applied=True graphtraj_home_removed=True "
    "user_sidecar_preserved=True second_yes_idempotent=True"
)
record_fact("FACT uninstall-reminders: files=4 listed_in_reminders=True byte_identical_after_every_yes=True")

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


def scrub(text: str) -> str:
    for old, new in replacements:
        if old:
            text = text.replace(old, new)
    return re.sub(r"/Users/[^/\s]+", "<HOME>", text)


summary_lines = [
    "Task 687 V verification summary (scrubbed)",
    "CLI: <venv-runtime>/bin/graphtraj | MCP: <venv-runtime>/bin/graphtraj-mcp",
    *facts,
]
scrubbed = scrub("\n".join(summary_lines) + "\n")
summary_out.parent.mkdir(parents=True, exist_ok=True)
summary_out.write_text(scrubbed, encoding="utf-8")
print("\n--- scrubbed summary ---")
print(scrubbed, end="")
PYEOF
    ck $? "$STEP installed graphtraj runtimes, MCP project_runtimes, and graphtraj uninstall passed in isolated scratch TMPDIR"
    [[ -s $RAW/V-summary.txt ]]; ck $? "$STEP scrubbed summary retained at $RAW/V-summary.txt"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $RAW/$STEP.txt
  settle $RAW/$STEP.txt
  verdict $STEP "none: Task 687 adoption verified (summary: $RAW/V-summary.txt; backup kept at $BK; rollback: zsh $BK/tools/steps.zsh R)" "zsh $BK/tools/steps.zsh R    (if rollback is needed; inspect $RAW/$STEP.txt)"
  ;;

R)
  say "R THE USER (normal Terminal, no host using .venv-runtime). Dialog: none."
  {
    [[ -e $BK/COMPLETE ]] || { print -r -- "STOP: no complete backup at $BK"; exit 1; }
    KEEP=$BK/after-install-$(date +%Y%m%dT%H%M%S)
    mkdir -p $KEEP
    mv $RT $KEEP/venv && cp -Rp $BK/venv $RT && diff -rq $BK/venv $RT > /dev/null
    ck $? "R target venv restored from $BK/venv"
    print -r -- "  restored: $(prod_versions) | $(cat $BK/versions.txt)"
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
