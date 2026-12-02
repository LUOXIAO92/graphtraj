#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 686 adoption steps: upgrade <Harness>/.venv-runtime to this Worktree's
# committed GraphTraj wheel (with a complete backup for rollback), then verify
# the installed public `graphtraj uninstall` command against an isolated scratch
# HOME / gemini dir / project under TMPDIR only (never the real HOME).
#
# Run one step at a time:  zsh <this file> <00|I|V|R>
#   00  Main, read only. Dialog: none. Checks Worktree clean, TARGET=HEAD,
#       TMPDIR outside the Harness, target venv present, no existing backup.
#   I   THE USER (in a normal Terminal after Main exits and no host uses the
#       target venv). Dialog: none. Backs up .venv-runtime, builds a wheel from
#       `git archive TARGET`, installs it with --no-deps into .venv-runtime,
#       checks pip check and `graphtraj uninstall --help`.
#   V   Main or THE USER (read only on production and real HOME). Dialog: none.
#       Runs installed `graphtraj uninstall` preview and --yes (--project,
#       --orphans, --global) against a scratch HOME/gemini/project under TMPDIR
#       only and prints PASS/FAIL facts.
#   R   THE USER (in a normal Terminal after Main exits). Dialog: none.
#       Restores .venv-runtime from the backup (moving the replaced venv to
#       after-install-<timestamp>).
#
# Rehearsal overrides (Engineer only; Main/user leave unset):
#   ADOPT686_H, ADOPT686_WT, ADOPT686_RT, ADOPT686_SCR, ADOPT686_BUILD_PYTHON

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
  SCR0=$H0/tmp/686
fi

H=${ADOPT686_H:-$H0}
WT=${ADOPT686_WT:-$WT0}
RT=${ADOPT686_RT:-$RT0}
SCR=${ADOPT686_SCR:-$SCR0}
RAW=$SCR/raw
BK=$SCR/backup
BUILD_PY=${ADOPT686_BUILD_PYTHON:-$([[ -x $HOME/miniconda3/bin/python3.13 ]] && print -r -- $HOME/miniconda3/bin/python3.13 || command -v python3)}

path=($HOME/.local/bin /opt/homebrew/bin /usr/local/bin $path)
clean() { env -i HOME=$HOME USER=${USER:-} PATH=${(j.:.)path} TERM=${TERM:-xterm} TMPDIR=${TMPDIR:-/tmp} LANG=${LANG:-en_US.UTF-8} "$@"; }
gg() { clean GIT_TERMINAL_PROMPT=0 git "$@"; }
say() { print -- "\n### $*"; }
next() { print -- "\n==> next (paste as is): $*"; }

OK=1
ck() {
  if [[ $1 == 0 ]]; then
    print -r -- "CHECK 686 $2: PASS${3:+ ($3)}"
  else
    print -r -- "CHECK 686 $2: FAIL${3:+ ($3)}"
    OK=0
  fi
}

verdict() {
  if (( OK )); then
    mkdir -p $RAW 2>/dev/null
    touch $RAW/$1.ok
    print -r -- ""
    print -r -- "VERDICT 686 $1: PASS"
    next "$2"
    return 0
  fi
  print -r -- ""
  print -r -- "VERDICT 686 $1: FAIL (see the FAIL and STOP lines)"
  next "$3"
  return 1
}

settle() {
  grep -qE ': FAIL|^STOP' $1 && OK=0
  grep -q '^END-OF-STEP$' $1 || { print -r -- "STOP: step ended before END-OF-STEP"; OK=0; }
}

target() { gg -C $WT rev-parse HEAD; }
prod_versions() {
  clean $RT/bin/python -c 'import importlib.metadata as m; print("graphtraj", m.version("graphtraj"), "| graftling", m.version("graftling"))' 2>&1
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
    [[ -x $RT/bin/python && -x $RT/bin/graphtraj ]]; ck $? "00 target venv has python and graphtraj ($RT)"
    [[ ! -e $BK ]]; ck $? "00 no existing backup at $BK"
    print -r -- "  installed now (info): $(prod_versions)"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $RAW/00.txt
  settle $RAW/00.txt
  verdict 00 "zsh $THIS I    (run by THE USER in a normal Terminal after stopping hosts using .venv-runtime)" "fix the failed preflight check and rerun: zsh $THIS 00"
  ;;

I)
  say "I THE USER (normal Terminal, no host using target venv). Dialog: none."
  rm -f $RAW/I.started
  {
    [[ ! -e $BK ]] || { print -r -- "STOP: $BK already exists; never overwrites a backup"; exit 1; }
    [[ -z $(gg -C $WT status --porcelain) ]] || { print -r -- "STOP: Worktree is not clean"; exit 1; }
    T=$(target)
    [[ -n $T && -x $RT/bin/python ]]; ck $? "I TARGET $T and target venv $RT ready"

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

    rm -rf $SCR/wsrc $SCR/wheels && mkdir -p $SCR/wsrc $SCR/wheels
    gg -C $WT archive $T | tar -x -C $SCR/wsrc
    ck $? "I exported git archive $T"

    clean $BUILD_PY -m pip wheel --no-deps --no-build-isolation --disable-pip-version-check --no-cache-dir -q -w $SCR/wheels $SCR/wsrc
    WHL=($SCR/wheels/graphtraj-*.whl(N))
    (( $#WHL == 1 )); ck $? "I built wheel ${WHL[1]:t}"
    (cd $SCR/wheels && shasum -a 256 *.whl > SHA256SUMS) && print -r -- "graphtraj $T" > $SCR/wheels/COMMIT

    clean $RT/bin/python -m pip install --force-reinstall --no-deps --no-index --disable-pip-version-check --no-cache-dir -q $WHL[1]
    ck $? "I installed ${WHL[1]:t} with --no-deps into $RT"

    pc=$(clean $RT/bin/python -m pip check --disable-pip-version-check 2>&1)
    ck $? "I pip check" "${pc[1,120]}"

    clean $RT/bin/graphtraj uninstall --help > /dev/null 2>&1
    ck $? "I installed graphtraj uninstall --help exits 0"
    print -r -- "  installed now: $(prod_versions)"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $RAW/I.txt
  settle $RAW/I.txt
  if (( ! OK )) && [[ -e $RAW/I.started ]]; then
    verdict I "" "zsh $BK/tools/steps.zsh R    (rollback from backup)"
    exit 1
  fi
  verdict I "zsh $THIS V" "report $RAW/I.txt (target venv unchanged)"
  ;;

V)
  say "V Main or THE USER (isolated scratch under TMPDIR only; real HOME untouched). Dialog: none."
  {
    [[ ${${TMPDIR:-/tmp}:A}/ != ${H:A}/* ]]; ck $? "V TMPDIR ${TMPDIR:-/tmp} is outside the Harness"
    [[ -x $RT/bin/graphtraj ]]; ck $? "V installed CLI present ($RT/bin/graphtraj)"

    VTMP=${${TMPDIR:-/tmp}:A}/adopt-686-V-$(date +%Y%m%dT%H%M%S)-$$
    mkdir -p $VTMP
    trap "rm -rf '$VTMP'" EXIT

    clean $RT/bin/python - "$RT/bin/graphtraj" "$VTMP" <<'PYEOF'
import hashlib, json, os, shutil, subprocess, sys
from pathlib import Path
import yaml

from graftling.antigravity import sidecar_id, sidecar_material
from graftling.claude import write_adoption
from graphtraj.runtimes.antigravity.host import configuration_material as ag_material
from graphtraj.runtimes.claude.host import adoption_material as claude_material

cli  = Path(sys.argv[1])
root = Path(sys.argv[2]).resolve()
home = root / "home"
gem  = home / ".gemini" / "config"
proj = root / "project"
gone = root / "deleted-project"

assert str(home) != str(Path.home()), "Refusing to run verification against real HOME"

proj.mkdir(parents=True)
gone.mkdir(parents=True)
(proj / ".graphtraj" / "state").mkdir(parents=True)
(proj / ".graphtraj" / "config.yml").write_text("version: 1\n", encoding="utf-8")

# Seed user settings, GraphTraj host files, desktop index + cache, and user-managed reminder file.
gem.mkdir(parents=True)
(gem / "config.json").write_text(json.dumps({"theme": "dark", "sidecars": {"keep-me": {"enabled": True}}}, indent=2), encoding="utf-8")
(gem / "sidecars" / "keep-me").mkdir(parents=True)
(gem / "sidecars" / "keep-me" / "sidecar.json").write_text('{"command": "keep"}\n', encoding="utf-8")

write_adoption(ag_material(proj, gemini_config_dir=gem, sidecar=True))
write_adoption(claude_material(proj, Path("/usr/local/bin/claude")))
write_adoption(sidecar_material(gem, sidecar_id("graphtraj", gone.resolve()), [sys.executable, "-m", "graphtraj.runtimes.antigravity.host", "sidecar", "--project", str(gone.resolve())]))

(home / ".graphtraj" / "usage-history").mkdir(parents=True)
(home / ".graphtraj" / "connections.yml").write_text("version: 1\n", encoding="utf-8")
(home / ".graphtraj" / "projects.json").write_text(json.dumps({
    "projects": [
        {"id": "p-live", "root": str(proj.resolve())},
        {"id": "p-gone", "root": str(gone.resolve())},
    ],
    "selected": "p-live",
}, indent=2), encoding="utf-8")
for pid in ("p-live", "p-gone"):
    h = hashlib.sha256(pid.encode()).hexdigest()
    (home / ".graphtraj" / "usage-history" / f"{h}.jsonl").write_text("{}\n", encoding="utf-8")

reminder_file = home / ".codex" / "config.toml"
reminder_file.parent.mkdir(parents=True)
reminder_text = '[mcp_servers.graphtraj]\ncommand = "graphtraj-mcp"\n'
reminder_file.write_text(reminder_text, encoding="utf-8")

shutil.rmtree(gone)

env = {k: v for k, v in os.environ.items() if k not in ("GRAPHTRAJ_UNINSTALL_HOME", "GRAPHTRAJ_GEMINI_CONFIG_DIR")}
env["HOME"] = str(home)

def run(*args: str) -> dict:
    done = subprocess.run([str(cli), "uninstall", *args], env=env, capture_output=True, text=True, check=True)
    return yaml.safe_load(done.stdout)

# 1. Preview writes nothing.
before_plugin = (proj / ".agents" / "plugins" / "graphtraj" / "plugin.json").read_bytes()
prev = run("--project", str(proj))
assert prev["mode"] == "project" and prev["applied"] is False and prev["blocked"] is False
assert (proj / ".agents" / "plugins" / "graphtraj" / "plugin.json").read_bytes() == before_plugin
assert any(item["path"] == str(reminder_file) for item in prev["reminders"])
print("  FACT preview: zero writes, reminders reported")

# 2. --project --yes cleans GraphTraj items, keeps .graphtraj/, user Sidecar, and reminder file.
app = run("--project", str(proj), "--yes")
assert app["applied"] is True
assert not (proj / ".agents").exists()
assert not (proj / ".claude").exists()
assert not (proj / ".mcp.json").exists()
assert (proj / ".graphtraj" / "config.yml").is_file()
assert reminder_file.read_text(encoding="utf-8") == reminder_text
assert (gem / "sidecars" / "keep-me" / "sidecar.json").is_file()
print("  FACT --project --yes: cleaned host files/sidecar/index/cache; kept .graphtraj and user files")

# 3. Idempotent second --yes.
again = run("--project", str(proj), "--yes")
assert again["delete_paths"] == [] and again["config_updates"] == []
print("  FACT idempotency: second --yes reports empty changes")

# 4. --orphans --yes cleans deleted project's Sidecar, index entry and cache.
orph = run("--orphans", "--yes")
assert orph["mode"] == "orphans" and orph["applied"] is True
assert not (gem / "sidecars" / sidecar_id("graphtraj", gone.resolve())).exists()
assert json.loads((home / ".graphtraj" / "projects.json").read_text())["projects"] == []
print("  FACT --orphans --yes: cleaned deleted project residue")

# 5. --global --yes removes ~/.graphtraj/ while keeping user Sidecar and reminder file.
glob = run("--global", "--yes")
assert glob["mode"] == "global" and glob["applied"] is True
assert not (home / ".graphtraj").exists()
assert (gem / "sidecars" / "keep-me" / "sidecar.json").is_file()
assert reminder_file.read_text(encoding="utf-8") == reminder_text
print("  FACT --global --yes: removed ~/.graphtraj/ and kept user Sidecar and reminders")
PYEOF
    ck $? "V installed graphtraj uninstall preview/--project/--orphans/--global passed in scratch TMPDIR"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $RAW/V.txt
  settle $RAW/V.txt
  verdict V "none: Task 686 adoption verified (backup kept at $BK; rollback: zsh $BK/tools/steps.zsh R)" "zsh $BK/tools/steps.zsh R    (if rollback is needed; inspect $RAW/V.txt)"
  ;;

R)
  say "R THE USER (normal Terminal, no host using target venv). Dialog: none."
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
  print -r -- "usage: zsh $THIS <00|I|V|R>"
  exit 2
  ;;
esac
