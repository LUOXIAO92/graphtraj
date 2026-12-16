#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 728 scope 2: upgrade <Harness>/.venv-runtime (RT) from graphtraj 0.15.1 | graftling 0.14.3 to graphtraj 0.15.2
# (built from this Worktree's HEAD) | graftling 0.14.4 (built from <Harness>/graftling tag v0.14.4), offline, and
# refresh the workspace Antigravity plugin configuration (--no-sidecar). A complete, diff-verified rollback backup of
# RT and the pre-refresh Antigravity host/plugin files goes to <Harness>/tmp/728/backup (refused if it exists).
# tmp/704/backup, tmp/710/backup and tmp/717/backup must exist and are only listed and compared, never written; I
# refuses when any is missing or changed since 00.
# No Claude host refresh: W proves `graphtraj claude-host` material is identical to RT's, and V proves every non-
# Antigravity Harness host file is unchanged since 00.
# Run one step at a time:  zsh <this file> <00|W|I|V|R|C>
#   00  Main, read only. Dialog: none. TMPDIR outside the Harness, clean Worktree at graphtraj 0.15.2 requiring
#       graftling>=0.14.4,<0.15, graftling tag v0.14.4 resolves to the expected commit, RT at graphtraj 0.15.1 |
#       graftling 0.14.3, tmp/704/backup, tmp/710/backup and tmp/717/backup present, no tmp/728/backup yet; records
#       every Harness host file's hash, the older backups' listings and the Task ids the installed RT reads.
#   W   Main. Dialog: none. Network: none. Builds both wheels into <Harness>/tmp/728/wheels (SHA256SUMS, COMMIT) and
#       validates them together in a scratch venv under TMPDIR (versions, pip check, packaged entry Skill and manuals
#       equal to the Worktree sources, new 0.14.4/0.15.2 public symbols including own_mcp_tools, gh_api PATH fallback
#       and task_integrate push_remote/push_worktree, Claude host material identical to RT's, Antigravity
#       configuration_material sets normalized mcp_config.json env.PATH and PreToolUse timeout 60). RT untouched.
#   I   THE USER in a normal Terminal (or Main under the standing exception) with no host using RT. Dialog: none.
#       Backs up RT, installs both wheels --force-reinstall --no-deps --no-index, backs up existing Antigravity host/
#       plugin files, runs `antigravity.host configuration --project <Harness> --write --no-sidecar`, verifies
#       `graphtraj --version`, pip check, doctor, runtimes and refreshed mcp_config.json (env.PATH) + hooks.json.
#       Prints R on any failure after start.
#   V   Main (after I). Dialog: none. Network: none. Backup complete; RT at graphtraj 0.15.2 | graftling 0.14.4;
#       installed share/graphtraj equals wheel; .agents/plugins/graphtraj/mcp_config.json (normalized env.PATH) and
#       hooks.json (PreToolUse timeout 60) match refreshed configuration output; every other Harness host file
#       unchanged since 00; production Task graph reads fully (full view parses, every 00 Task id present, details of a
#       sample read); doctor and runtimes exit 0; older backups unchanged since 00.
#   R   THE USER (no host using RT). Dialog: none. Restores RT and backed-up Antigravity host/plugin files from the
#       backup (replaced venv and files kept in backup/after-install-<time>). Run the copy in backup/tools.
#   C   Main, after acceptance. Dialog: none. Removes <Harness>/tmp/728 except backup/, and /tmp/graphtraj-728-* only
#       with scripts/verify-728's mark. Every tmp/*/backup stays untouched.
# Rehearsal overrides (Engineer only; Main leaves them unset): ADOPT728_H ADOPT728_RT ADOPT728_SCR ADOPT728_TMP
#   ADOPT728_G (graftling repository)
emulate -L zsh
setopt pipe_fail no_unset extended_glob
THIS=${0:A} SD=${0:A:h} STEP=${1:-}
if [[ -f $SD/HARNESS ]]; then H0=$(<$SD/HARNESS) WT0=$(<$SD/WORKTREE) RT0=$(<$SD/RT) SCR0=${SD:h:h}
else WT0=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel 2>/dev/null); H0=${WT0:h:h:h:h}; RT0=$H0/.venv-runtime; SCR0=; fi
H=${ADOPT728_H:-$H0} WT=$WT0 RT=${ADOPT728_RT:-$RT0}; SCR=${ADOPT728_SCR:-${SCR0:-$H/tmp/728}}
G=${ADOPT728_G:-$H/graftling}
TMPP=${ADOPT728_TMP:-/tmp}
RAW=$SCR/raw BK=$SCR/backup WHEELS=$SCR/wheels
TAG=v0.14.4 TAGCOMMIT=c99be66f58a87db5b78f73d631d90b12a48bf77e
GNEW=0.14.4 PNEW=0.15.2 GOLD=0.14.3 POLD=0.15.1
KEEP_BACKUPS=(704 710 717)   # older rollback backups that must exist and stay unchanged
# Non-Antigravity Harness host files whose bytes must stay unchanged across 00 -> V.
OTHER_HOSTFILES=(.codex/hooks.json .codex/config.toml .graphtraj/claude-host/config.json .mcp.json .claude/settings.local.json)
# Antigravity workspace host/plugin paths refreshed by `antigravity.host configuration --write --no-sidecar`.
AG_HOSTFILES=(.graphtraj/antigravity-host/config.json .agents/plugins/graphtraj/plugin.json
              .agents/plugins/graphtraj/mcp_config.json .agents/plugins/graphtraj/hooks.json
              .agents/plugins/graphtraj/register_agentapi.py)
PLUGIN=.claude/skills/graphtraj-claude-host ENTRY=.claude/skills/graphtraj HOOK=.claude/skills/graphtraj-claude-host/hooks/host_context.mjs
SAMPLE=8   # Tasks whose details V reads (spread over the stored ids)
path=($HOME/.local/bin /opt/homebrew/bin /usr/local/bin $path)
clean() { env -i HOME=$HOME USER=${USER:-} PATH=${(j.:.)path} TERM=${TERM:-xterm} TMPDIR=${TMPDIR:-/tmp} LANG=${LANG:-en_US.UTF-8} "$@"; }
gg() { clean GIT_TERMINAL_PROMPT=0 git "$@"; }
say() { print -- "\n### $*"; }
next() { print -- "\n==> next (paste as is): $*"; }
san() { sed "s#${H:A}#<Harness>#g; s#$H#<Harness>#g; s#$HOME#<HOME>#g"; }
OK=1
ck() { if [[ $1 == 0 ]]; then print -r -- "CHECK 728 $2: PASS${3:+ ($3)}"; else print -r -- "CHECK 728 $2: FAIL${3:+ ($3)}"; OK=0; fi; }
verdict() {
  if (( OK )); then print -- "\nVERDICT 728 $1: PASS"; next "$2"; return 0; fi
  print -- "\nVERDICT 728 $1: FAIL (see the FAIL and STOP lines)"; next "$3"; return 1
}
settle() { grep -qE ': FAIL|^STOP' $1 && OK=0; grep -q '^END-OF-STEP$' $1 || { print -r -- "STOP: step ended before END-OF-STEP"; OK=0; }; }
versions() { clean $RT/bin/python -I -c 'import importlib.metadata as m; print("graphtraj", m.version("graphtraj"), "| graftling", m.version("graftling"))' 2>&1; }
# Every older rollback backup's files with size and modification time (tmp/728/backup excluded); never written.
older() { local d; for d in $H/tmp/*/backup(N/); do [[ $d == $BK ]] && continue; find $d -type f -exec stat -f '%z %m %N' {} + | sort; done; }
kept() { local n; for n in $KEEP_BACKUPS; do [[ -d $H/tmp/$n/backup ]] || return 1; done; }
other_hashes() {
  local f t
  for f in $OTHER_HOSTFILES; do if [[ -f $H/$f ]]; then print -r -- "$f $(shasum -a 256 $H/$f | cut -d' ' -f1)"; else print -r -- "$f absent"; fi; done
  if [[ -d $H/$PLUGIN ]]; then (cd $H && find $PLUGIN -type f ! -name .DS_Store -print0 | sort -z | xargs -0 shasum -a 256)
  else print -r -- "$PLUGIN absent"; fi
  if [[ -L $H/$ENTRY ]]; then t=$(readlink $H/$ENTRY); print -r -- "$ENTRY symlink -> $t SKILL.md $(shasum -a 256 $H/$ENTRY/SKILL.md 2>/dev/null | cut -d' ' -f1)"
  elif [[ -d $H/$ENTRY ]]; then (cd $H && find $ENTRY -type f -print0 | sort -z | xargs -0 shasum -a 256)
  else print -r -- "$ENTRY absent"; fi
}
ag_hashes() {
  local f
  for f in $AG_HOSTFILES; do if [[ -f $H/$f ]]; then print -r -- "$f $(shasum -a 256 $H/$f | cut -d' ' -f1)"; else print -r -- "$f absent"; fi; done
}
graph_ids() {  # task ids the installed RT reads from the Harness, one per line; exit status of the read
  (cd $H && clean $RT/bin/graphtraj task graph --view full 2> $RAW/graph-$1.err) > $RAW/graph-$1.yml || return 1
  clean $RT/bin/python -I -c 'import sys, yaml; g = yaml.safe_load(open(sys.argv[1])); print("\n".join(sorted(str(t["task_id"]) for t in g["tasks"])))' $RAW/graph-$1.yml
}
cli_checks() {  # $1 label
  local out r
  out=$(cd $H && clean $RT/bin/graphtraj --version 2>&1); r=$?
  print -r -- "$out" | sed 's/^/  version: /'
  [[ $r == 0 && $out == "graphtraj $PNEW"$'\n'"graftling $GNEW" ]]; ck $? "$1 graphtraj --version prints graphtraj $PNEW and graftling $GNEW"
  out=$(cd $H && clean $RT/bin/graphtraj doctor 2>&1); r=$?
  print -r -- "$out" | head -15 | san | sed 's/^/  doctor: /'; ck $r "$1 graphtraj doctor in <Harness> exits 0"
  out=$(cd $H && clean $RT/bin/graphtraj runtimes 2>&1); r=$?
  print -r -- "$out" | head -40 | san | sed 's/^/  runtimes: /'; ck $r "$1 graphtraj runtimes in <Harness> exits 0"
}
# The Claude host material a Python installation would write for one scratch root (its own python path masked).
MATERIAL='import json, sys
from pathlib import Path
from graphtraj.runtimes.claude.host import adoption_material
root = Path(sys.argv[1]); root.mkdir(parents=True, exist_ok=True)
material = adoption_material(root, Path("/claude-probe"))
masked = {k[len(str(root.resolve())):]: (v if isinstance(v, str) else json.dumps(v, sort_keys=True)).replace(sys.executable, "<PY>")
          for k, v in material.items()}
json.dump(masked, open(sys.argv[2], "w"), sort_keys=True, indent=1)'
# Verify Antigravity hooks.json and mcp_config.json on disk match refreshed configuration_material
# (PreToolUse timeout 60 and idempotent normalized POSIX env.PATH).
VERIFY_AG_CONFIG='import json, os, sys
from pathlib import Path
from graphtraj.runtimes.antigravity.host import PRE_TOOL_USE_TIMEOUT, configuration_material, normalize_posix_path
project = Path(sys.argv[1]).resolve()
expected = configuration_material(project, sidecar=False)
hooks_path = project / ".agents" / "plugins" / "graphtraj" / "hooks.json"
on_disk_hooks = json.loads(hooks_path.read_text(encoding="utf-8"))
want_hooks = expected[str(hooks_path)]
assert on_disk_hooks == want_hooks, f"hooks.json differs from configuration_material({project})"
timeouts = [h.get("timeout") for g in on_disk_hooks["graphtraj"]["PreToolUse"] for h in g["hooks"]]
assert timeouts and all(t == 60 for t in timeouts) and PRE_TOOL_USE_TIMEOUT == 60, timeouts
mcp_path = project / ".agents" / "plugins" / "graphtraj" / "mcp_config.json"
on_disk_mcp = json.loads(mcp_path.read_text(encoding="utf-8"))
want_mcp = expected[str(mcp_path)]
server = on_disk_mcp["mcpServers"]["graphtraj"]
want_server = want_mcp["mcpServers"]["graphtraj"]
assert server["command"] == sys.executable == want_server["command"], server
assert server["args"] == want_server["args"], (server["args"], want_server["args"])
env_path = (server.get("env") or {}).get("PATH")
assert isinstance(env_path, str) and env_path, server
assert env_path == normalize_posix_path(env_path), f"mcp_config env.PATH not normalized: {env_path!r}"
entries = env_path.split(os.pathsep)
expected_std = [d for d in (str(Path.home() / ".local" / "bin"), "/opt/homebrew/bin", "/opt/homebrew/sbin", "/usr/local/bin") if Path(d).is_dir()]
missing_std = [d for d in expected_std if d not in entries]
assert not missing_std, f"mcp_config env.PATH missing standard dirs: {missing_std}"
print(f"hooks.json PreToolUse timeout={timeouts}; mcp_config.json python matches RT and env.PATH normalized ({len(entries)} entries, standard dirs present: {len(expected_std)})")'
mkdir -p $RAW 2>/dev/null

case $STEP in
00)
  say "00 Main, read only. Dialog: none."
  {
    [[ ${${TMPDIR:-/tmp}:A}/ != ${H:A}/* ]]; ck $? "00 TMPDIR outside the Harness"
    [[ -z $(gg -C $WT status --porcelain) ]]; ck $? "00 Worktree clean"
    v=$(gg -C $WT show HEAD:pyproject.toml | grep -E -m2 '^version|graftling>='); [[ $v == *\"$PNEW\"* && $v == *"graftling>=$GNEW,<0.15"* ]]; ck $? "00 HEAD $(gg -C $WT rev-parse --short HEAD) is graphtraj $PNEW requiring graftling>=$GNEW,<0.15" "${v//$'\n'/ }"
    v=$(gg -C $G rev-parse "$TAG^{commit}" 2>&1); [[ $v == $TAGCOMMIT ]]; ck $? "00 graftling tag $TAG resolves to ${TAGCOMMIT[1,8]}" "found ${v[1,12]}"
    kept; ck $? "00 the older backups tmp/${(j:/backup, tmp/:)KEEP_BACKUPS}/backup exist (never touched)"
    print -r -- "  older backups (never touched): $(print -r -- $H/tmp/*/backup(N/) | san)"
    older > $RAW/backups-00.txt
    [[ -x $RT/bin/python && -x $RT/bin/graphtraj && -x $RT/bin/graphtraj-mcp ]]; ck $? "00 RT has python, graphtraj, graphtraj-mcp"
    v=$(versions); [[ $v == "graphtraj $POLD | graftling $GOLD" ]]; ck $? "00 RT is graphtraj $POLD | graftling $GOLD" "$v"
    [[ ! -e $BK ]]; ck $? "00 no backup at <Harness>/tmp/728/backup yet"
    other_hashes > $RAW/other-hostfiles-00.txt
    ag_hashes > $RAW/ag-hostfiles-00.txt
    cat $RAW/other-hostfiles-00.txt $RAW/ag-hostfiles-00.txt > $RAW/hostfiles-00.txt
    print -r -- "  non-Antigravity host files recorded ($(wc -l < $RAW/other-hostfiles-00.txt | tr -d ' ') lines):"; san < $RAW/other-hostfiles-00.txt | sed 's/^/    /'
    print -r -- "  Antigravity host/plugin files recorded ($(wc -l < $RAW/ag-hostfiles-00.txt | tr -d ' ') lines):"; san < $RAW/ag-hostfiles-00.txt | sed 's/^/    /'
    graph_ids 00 > $RAW/ids-00.txt; ck $? "00 installed RT reads the Harness Task graph" "$(wc -l < $RAW/ids-00.txt | tr -d ' ') Tasks"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $RAW/00.txt
  settle $RAW/00.txt
  verdict 00 "zsh $THIS W" "fix the FAIL lines and rerun: zsh $THIS 00" ;;

W)
  say "W Main. Dialog: none. Network: none. Builds and validates both wheels; RT untouched."
  {
    T=$(gg -C $WT rev-parse HEAD) GT=$(gg -C $G rev-parse "$TAG^{commit}")
    [[ -z $(gg -C $WT status --porcelain) ]]; ck $? "W Worktree clean"
    [[ $GT == $TAGCOMMIT ]]; ck $? "W graftling $TAG = ${GT[1,12]}"
    BUILD=$(clean $RT/bin/python -I -c 'import sys; print(sys._base_executable)'); [[ -x $BUILD ]]; ck $? "W build python resolved"
    WTMP=${${TMPDIR:-/tmp}:A}/adopt-728-W-$$; rm -rf $WTMP; mkdir -p $WTMP/src $WTMP/gsrc; trap "rm -rf '$WTMP'" EXIT
    rm -rf $WHEELS; mkdir -p $WHEELS
    gg -C $WT archive $T | tar -x -C $WTMP/src; ck $? "W git archive graphtraj $T"
    gg -C $G archive $TAG | tar -x -C $WTMP/gsrc; ck $? "W git archive graftling $TAG"
    for s in $WTMP/gsrc $WTMP/src; do
      (cd $WTMP && clean $BUILD -m pip wheel -q --no-deps --no-build-isolation --no-cache-dir --disable-pip-version-check -w $WHEELS $s) 2>&1 | grep -v -i cache
    done
    GW=($WHEELS/graftling-$GNEW-py3-none-any.whl(N)) PW=($WHEELS/graphtraj-$PNEW-py3-none-any.whl(N))
    (( $#GW == 1 && $#PW == 1 && $(print -l $WHEELS/*.whl | wc -l) == 2 )); ck $? "W wheels ${GW[1]:t} and ${PW[1]:t}"
    (cd $WHEELS && shasum -a 256 *.whl > SHA256SUMS) && print -r -- "graftling $GT"$'\n'"graphtraj $T" > $WHEELS/COMMIT; ck $? "W SHA256SUMS and COMMIT written"
    clean $BUILD -m venv $WTMP/venv
    RS=$(print $RT/lib/python3*/site-packages(N[1])) D=$(clean $WTMP/venv/bin/python -I -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
    for f in $RS/*(N); do case ${f:t} in graphtraj|graphtraj-*|graftling|graftling-*|pip|pip-*|__pycache__) ;; *) cp -Rp $f $D/;; esac; done
    clean $WTMP/venv/bin/python -m pip install -q --no-deps --no-index --disable-pip-version-check $GW[1] $PW[1]; ck $? "W both wheels installed into a scratch venv seeded from RT's other packages"
    v=$(clean $WTMP/venv/bin/python -I - $WTMP/src $PNEW $GNEW <<'EOF'
import importlib.metadata as m, inspect, sys, sysconfig, tomllib
from pathlib import Path
src, want, gwant = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
assert (m.version('graphtraj'), m.version('graftling')) == (want, gwant), (m.version('graphtraj'), m.version('graftling'))
from graftling.antigravity import AntigravityExecution
from graftling.antigravity.hook import PRE_TOOL_DECISIONS, handle  # noqa: F401
assert PRE_TOOL_DECISIONS == ('allow', 'deny', 'ask', 'force_ask'), PRE_TOOL_DECISIONS
assert callable(getattr(AntigravityExecution, 'own_mcp_tools', None))
from graftling.pi.execution import runtime_read_paths  # noqa: F401
from graftling.pi import pi_destination  # noqa: F401
from graphtraj.graph.github_backup import _gh_executable, gh_api  # noqa: F401
from graphtraj.interfaces.tools import TOOLS
from graphtraj.runtimes.antigravity.host import (
    PRE_TOOL_USE_TIMEOUT,
    ReviewingAntigravityCalls,
    configuration_material,
    normalize_posix_path,
)  # noqa: F401
from graphtraj.runtimes.antigravity.managed_session import AntigravityChildExecution, AntigravityManagedExecution
from graphtraj.runtimes.antigravity.review import REVIEWED_OPERATIONS, prepare_preapproval, proposal_snapshot  # noqa: F401
from graphtraj.teams.task_integration import integrate_task
assert PRE_TOOL_USE_TIMEOUT == 60, PRE_TOOL_USE_TIMEOUT
assert len(REVIEWED_OPERATIONS) == 5, REVIEWED_OPERATIONS
assert callable(getattr(AntigravityManagedExecution, 'own_mcp_tools', None))
assert callable(getattr(AntigravityChildExecution, 'own_mcp_tools', None))
sig = inspect.signature(integrate_task).parameters
assert 'push_remote' in sig and 'push_worktree' in sig, list(sig)
ti_props = TOOLS['task_integrate'].input_schema['properties']
assert 'push_remote' in ti_props and 'push_worktree' in ti_props, list(ti_props)
prefix = Path(sysconfig.get_paths()['data'])
files = tomllib.loads((src / 'pyproject.toml').read_text())['tool']['setuptools']['data-files']
need = {'share/graphtraj/skills/graphtraj', 'share/graphtraj/manuals/setup-project',
        'share/graphtraj/manuals/task-breakdown', 'share/graphtraj/manuals/task-delivery'}
assert need <= set(files), need - set(files)
count = 0
for destination, sources in files.items():
    for source in sources:
        installed = prefix / destination / Path(source).name
        assert installed.read_bytes() == (src / source).read_bytes(), f'{installed} differs from {source}'
        count += 1
print(f'graphtraj {want} graftling {gwant}; 0.14.4/0.15.2 public symbols verified; {count} packaged entry Skill/manual files equal the Worktree')
EOF
); ck $? "W versions, new public symbols, packaged entry Skill and manuals" "$v"
    v=$(clean $WTMP/venv/bin/python -m pip check --disable-pip-version-check 2>&1); ck $? "W pip check" "${v[1,100]}"
    # Prove Claude host material is unchanged (no claude-host refresh needed).
    clean $RT/bin/python -I -c "$MATERIAL" $WTMP/material-root $WTMP/material-old.json \
      && clean $WTMP/venv/bin/python -I -c "$MATERIAL" $WTMP/material-root $WTMP/material-new.json; ck $? "W Claude host material computed by RT ($POLD) and the scratch venv ($PNEW)"
    n=$(clean $WTMP/venv/bin/python -I -c 'import json, sys; print(len(json.load(open(sys.argv[1]))))' $WTMP/material-new.json 2>&1)
    cmp -s $WTMP/material-old.json $WTMP/material-new.json; r=$?
    ck $r "W Claude host material ($n files incl. host_context.mjs and the entry Skill) identical: no claude-host refresh"
    (( r )) && { diff $WTMP/material-old.json $WTMP/material-new.json | head -20; print -r -- "STOP: the Claude host material changed; ask the team"; }
    # Prove Antigravity configuration_material produces both normalized mcp_config.json env.PATH and PreToolUse timeout 60.
    v=$(clean $WTMP/venv/bin/python -I - $WTMP/ag-root <<'EOF'
import os, sys
from pathlib import Path
from graphtraj.runtimes.antigravity.host import configuration_material, normalize_posix_path
root = Path(sys.argv[1]).resolve()
root.mkdir(parents=True, exist_ok=True)
material = configuration_material(root, sidecar=False)
hooks_key = str(root / '.agents' / 'plugins' / 'graphtraj' / 'hooks.json')
hooks = material[hooks_key]['graphtraj']
timeouts = [h.get('timeout') for g in hooks['PreToolUse'] for h in g['hooks']]
assert timeouts and all(t == 60 for t in timeouts), timeouts
mcp_key = str(root / '.agents' / 'plugins' / 'graphtraj' / 'mcp_config.json')
env_path = material[mcp_key]['mcpServers']['graphtraj'].get('env', {}).get('PATH')
assert isinstance(env_path, str) and env_path == normalize_posix_path(env_path), env_path
entries = env_path.split(os.pathsep)
expected_std = [d for d in (str(Path.home() / '.local' / 'bin'), '/opt/homebrew/bin', '/opt/homebrew/sbin', '/usr/local/bin') if Path(d).is_dir()]
assert all(d in entries for d in expected_std), (expected_std, entries)
print(f'{len(material)} Antigravity material files; hooks.json PreToolUse timeout={timeouts}; mcp_config.json env.PATH normalized ({len(entries)} entries)')
EOF
); ck $? "W Antigravity configuration_material sets mcp_config.json env.PATH and PreToolUse timeout 60" "$v"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $RAW/W.txt
  settle $RAW/W.txt
  verdict W "zsh $THIS I    (THE USER in a normal Terminal with no host using .venv-runtime; or Main under the standing exception)" "report $RAW/W.txt to the team" ;;

I)
  say "I THE USER (no host using .venv-runtime). Dialog: none."
  rm -f $RAW/I.started
  {
    [[ ! -e $BK ]] || { print -r -- "STOP: <Harness>/tmp/728/backup exists; a backup is never overwritten"; exit 1; }
    kept || { print -r -- "STOP: one of tmp/${(j:/backup, tmp/:)KEEP_BACKUPS}/backup is missing; they must stay as they are"; exit 1; }
    [[ -f $RAW/backups-00.txt ]] || { print -r -- "STOP: run 00 first (no listing of the older backups)"; exit 1; }
    older > $RAW/backups-I.txt; cmp -s $RAW/backups-00.txt $RAW/backups-I.txt || { print -r -- "STOP: an older tmp/*/backup changed since 00; report it, nothing installed"; exit 1; }
    [[ -z $(gg -C $WT status --porcelain) ]] || { print -r -- "STOP: Worktree not clean"; exit 1; }
    T=$(gg -C $WT rev-parse HEAD) GT=$(gg -C $G rev-parse "$TAG^{commit}")
    [[ $(<$WHEELS/COMMIT) == "graftling $GT"$'\n'"graphtraj $T" ]] 2>/dev/null || { print -r -- "STOP: wheels/COMMIT does not match HEAD and $TAG; run W"; exit 1; }
    (cd $WHEELS && shasum -a 256 -c SHA256SUMS > /dev/null 2>&1) || { print -r -- "STOP: SHA256SUMS check failed; run W"; exit 1; }
    { grep -q 'identical: no claude-host refresh: PASS' $RAW/W.txt && grep -q 'mcp_config.json env.PATH and PreToolUse timeout 60: PASS' $RAW/W.txt && ! grep -qE ': FAIL|^STOP' $RAW/W.txt; } 2>/dev/null \
      || { print -r -- "STOP: W did not pass cleanly; run W"; exit 1; }
    GW=($WHEELS/graftling-$GNEW-py3-none-any.whl(N)) PW=($WHEELS/graphtraj-$PNEW-py3-none-any.whl(N))
    (( $#GW == 1 && $#PW == 1 )) || { print -r -- "STOP: expected the two wheels"; exit 1; }
    [[ $(versions) == "graphtraj $POLD | graftling $GOLD" ]] || { print -r -- "STOP: RT is not graphtraj $POLD | graftling $GOLD: $(versions)"; exit 1; }
    ck 0 "I pre-install checks (backup absent, older backups unchanged, clean Worktree, wheels = $T / ${GT[1,12]}, SHA256 ok, RT at $POLD | $GOLD)"
    mkdir -p $BK/tools && chmod 700 $BK
    cp -p $THIS $BK/tools/steps.zsh; print -r -- $H > $BK/tools/HARNESS; print -r -- $WT > $BK/tools/WORKTREE; print -r -- $RT > $BK/tools/RT
    print -r -- "before: $(versions)" > $BK/versions.txt
    cp -Rp $RT $BK/venv && diff -rq $RT $BK/venv > /dev/null; ck $? "I RT copied and diff-verified at <Harness>/tmp/728/backup/venv"
    (( OK )) || { print -r -- "STOP: backup failed; RT untouched"; exit 1; }
    touch $BK/COMPLETE $RAW/I.started
    clean $RT/bin/python -m pip install --force-reinstall --no-deps --no-index --disable-pip-version-check --no-cache-dir -q $GW[1] $PW[1]; ck $? "I installed ${GW[1]:t} and ${PW[1]:t} (--force-reinstall --no-deps --no-index)"
    v=$(clean $RT/bin/python -m pip check --disable-pip-version-check 2>&1); ck $? "I pip check" "${v[1,100]}"
    v=$(versions); [[ $v == "graphtraj $PNEW | graftling $GNEW" ]]; ck $? "I RT is graphtraj $PNEW | graftling $GNEW" "$v"
    # Preview the Antigravity workspace files to be written, back them up with diff verification, then refresh.
    (cd $H && clean $RT/bin/python -P -m graphtraj.runtimes.antigravity.host configuration --project $H --no-sidecar > $RAW/I-ag-preview.json 2> $RAW/I-ag-preview.err); ck $? "I Antigravity host configuration preview (--no-sidecar)" "$(san < $RAW/I-ag-preview.err | tr '\n' ' ' | cut -c1-160)"
    rel=(${(f)"$(clean $RT/bin/python -I -c 'import json, sys; h = sys.argv[1].rstrip("/") + "/"; print("\n".join(sorted(k[len(h):] for k in json.load(open(sys.argv[2])) if k.startswith(h))))' ${H:A} $RAW/I-ag-preview.json)"})
    print -r -- "  Antigravity refresh writes: ${rel[*]}"
    tops=(); for f in $AG_HOSTFILES $rel; do (( ${tops[(Ie)$f]} )) || tops+=$f; done
    mkdir -p $BK/antigravity-host-files; : > $BK/antigravity-host-files/MANIFEST
    for f in $tops; do
      if [[ -e $H/$f || -L $H/$f ]]; then mkdir -p $BK/antigravity-host-files/${f:h} && cp -RPp $H/$f $BK/antigravity-host-files/$f && print -r -- "saved $f" >> $BK/antigravity-host-files/MANIFEST
      else print -r -- "absent $f" >> $BK/antigravity-host-files/MANIFEST; fi
    done
    bad=0; for f in ${(f)"$(grep '^saved ' $BK/antigravity-host-files/MANIFEST | cut -c7- || true)"}; do
      [[ -n $f ]] || continue
      if [[ -L $H/$f ]]; then [[ -L $BK/antigravity-host-files/$f && $(readlink $H/$f) == $(readlink $BK/antigravity-host-files/$f) ]] || bad=1
      else diff -rq $H/$f $BK/antigravity-host-files/$f > /dev/null || bad=1; fi
    done
    nsaved=$(grep -c '^saved ' $BK/antigravity-host-files/MANIFEST || true)
    nabsent=$(grep -c '^absent ' $BK/antigravity-host-files/MANIFEST || true)
    (( ! bad )); ck $? "I Antigravity host/plugin files backed up ($nsaved saved, $nabsent absent)"
    (( OK )) || { print -r -- "STOP: Antigravity host/plugin backup failed; no refresh written"; exit 1; }
    touch $BK/antigravity-host-files/COMPLETE
    (cd $H && clean $RT/bin/python -P -m graphtraj.runtimes.antigravity.host configuration --project $H --write --no-sidecar > $RAW/I-ag-write.json 2> $RAW/I-ag-write.err); ck $? "I Antigravity host configuration refreshed (--write --no-sidecar)" "$(san < $RAW/I-ag-write.err | tr '\n' ' ' | cut -c1-160)"
    v=$(clean $RT/bin/python -P -c "$VERIFY_AG_CONFIG" $H 2>&1 | san); ck $? "I refreshed .agents/plugins/graphtraj/mcp_config.json and hooks.json verified" "$v"
    cli_checks I
    print -r -- "  installed now: $(versions)"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $RAW/I.txt
  settle $RAW/I.txt
  if (( ! OK )) && [[ -e $RAW/I.started ]]; then verdict I "" "zsh $BK/tools/steps.zsh R    (rollback from the backup)"; exit 1; fi
  verdict I "zsh $THIS V    (Main)" "report $RAW/I.txt to the team (RT unchanged)" ;;

V)
  say "V Main. Dialog: none. Network: none."
  {
    [[ -e $BK/COMPLETE && -e $BK/antigravity-host-files/COMPLETE ]]; ck $? "V backup complete at <Harness>/tmp/728/backup (venv and Antigravity host/plugin files)"
    v=$(versions); [[ $v == "graphtraj $PNEW | graftling $GNEW" ]]; ck $? "V RT is graphtraj $PNEW | graftling $GNEW" "$v"
    PW=($WHEELS/graphtraj-$PNEW-py3-none-any.whl(N))
    v=$(clean $RT/bin/python -I - $PW[1] <<'EOF'
import sys, sysconfig, zipfile
from pathlib import Path
prefix = Path(sysconfig.get_paths()['data'])
with zipfile.ZipFile(sys.argv[1]) as wheel:
    members = [n for n in wheel.namelist() if '.data/data/share/graphtraj/' in n and not n.endswith('/')]
    assert any('/skills/graphtraj/SKILL.md' in n for n in members) and any('/manuals/' in n for n in members), members
    for name in members:
        installed = prefix / name.split('.data/data/', 1)[1]
        assert installed.read_bytes() == wheel.read(name), f'{installed} differs from the wheel'
print(f'{len(members)} share/graphtraj files (entry Skill and manuals) equal the wheel')
EOF
); ck $? "V installed share/graphtraj/manuals/** and skills/graphtraj/SKILL.md" "$v"
    v=$(clean $RT/bin/python -P -c "$VERIFY_AG_CONFIG" $H 2>&1 | san); ck $? "V .agents/plugins/graphtraj/mcp_config.json (env.PATH) and hooks.json (PreToolUse timeout 60) verified" "$v"
    other_hashes > $RAW/other-hostfiles-V.txt
    diff $RAW/other-hostfiles-00.txt $RAW/other-hostfiles-V.txt | san; ck $? "V every non-Antigravity Harness host file (Claude, Codex, entry Skill) unchanged since 00 ($(wc -l < $RAW/other-hostfiles-V.txt | tr -d ' ') lines)"
    if [[ -f $H/.graphtraj/claude-host/config.json ]]; then
      grep -q "on('tool.run'" $H/$HOOK; ck $? "V $HOOK still has on('tool.run'"
      clean node --check $H/$HOOK; ck $? "V node --check $HOOK"
      clean $RT/bin/python -I -c 'import json, sys; c = json.load(open(sys.argv[1])); s = json.load(open(sys.argv[2]))["env"]; m = json.load(open(sys.argv[3]))["mcpServers"]["graphtraj"]; assert s["GRAFTLING_CLAUDE_HOST_PYTHON"] == m["command"] == sys.argv[4], (s, m); assert c["claude"], c' \
        $H/.graphtraj/claude-host/config.json $H/.claude/settings.local.json $H/.mcp.json $RT/bin/python 2>&1 | san; ck $? "V settings env and .mcp.json still name RT's python; config.json names a Claude Code"
    else
      [[ -n ${ADOPT728_H:-} ]]; ck $? "V Claude host material present" "$([[ -n ${ADOPT728_H:-} ]] && print 'absent in this rehearsal Harness' || print 'absent in the production Harness')"
    fi
    # The production Task graph through the upgraded RT: full view, every 00 id, details of a sample.
    graph_ids V > $RAW/ids-V.txt; r=$?
    ck $r "V graphtraj task graph --view full in <Harness> exits 0 and parses" "$(wc -l < $RAW/ids-V.txt | tr -d ' ') Tasks; stderr: $(head -c 160 $RAW/graph-V.err | tr '\n' ' ' | san)"
    missing=$(comm -23 $RAW/ids-00.txt $RAW/ids-V.txt | tr '\n' ' '); [[ -z $missing ]]; ck $? "V every Task id read in 00 is read now" "missing: ${missing:-none}"
    (cd $H && clean $RT/bin/graphtraj task graph > $RAW/graph-current.yml 2>&1); ck $? "V graphtraj task graph (default view) exits 0"
    v=$(clean $RT/bin/python -I - $RAW/graph-V.yml $SAMPLE <<'EOF'
import sys, yaml
g = yaml.safe_load(open(sys.argv[1])); want = int(sys.argv[2])
tasks = g['tasks']
dependent = [t for t in tasks if t.get('dependencies')]
pool = dependent or tasks
step = max(1, len(pool) // want)
pick = [str(t['task_id']) for t in pool[::step]][:want]
print(f'{len(tasks)} Tasks; {len(dependent)} with dependencies; sample: {" ".join(pick)}')
EOF
); ck $? "V a sample of Tasks to read in detail" "$v"
    pick=(${=${v##*sample: }})
    (( $#pick )); ck $? "V the sample is not empty" "${#pick} Tasks"
    for id in $pick; do
      (cd $H && clean $RT/bin/graphtraj task graph --view full --details $id > $RAW/details-$id.yml 2>&1); r=$?
      d=$(clean $RT/bin/python -I -c 'import sys, yaml; d = yaml.safe_load(open(sys.argv[1]))["details"][sys.argv[2]]; assert d["body"] is not None and isinstance(d["dependency_artifacts"], dict), d; print("status", d["status"], "dependencies", d["dependencies"], "dependency_artifacts", d["dependency_artifacts"] or "{}")' $RAW/details-$id.yml $id 2>&1 | tail -1)
      ck $(( r || $? )) "V details of Task $id read" "exit $r; ${d[1,200]}"
    done
    cli_checks V
    older > $RAW/backups-V.txt; cmp -s $RAW/backups-00.txt $RAW/backups-V.txt; ck $? "V older tmp/*/backup (tmp/${(j:/backup, tmp/:)KEEP_BACKUPS}/backup included) unchanged since 00 ($(wc -l < $RAW/backups-00.txt | tr -d ' ') listed files)"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $RAW/V.txt
  settle $RAW/V.txt
  verdict V "VERIFY728_SANDBOX_PYTHON=<python with agent_sandbox> VERIFY728_SANDBOX_PATH=<PATH holding srt and node> zsh $WT/scripts/verify-728/steps.zsh preflight    (Main fills in the two values; report $RAW/V.txt first. Backup kept; rollback: zsh $BK/tools/steps.zsh R)" "zsh $BK/tools/steps.zsh R    (if rollback is needed; report $RAW/V.txt)" ;;

R)
  say "R THE USER (no host using .venv-runtime). Dialog: none."
  {
    [[ -e $BK/COMPLETE ]] || { print -r -- "STOP: no complete backup"; exit 1; }
    KEEP=$BK/after-install-$(date +%Y%m%dT%H%M%S); mkdir -p $KEEP/antigravity-host-files
    mv $RT $KEEP/venv && cp -Rp $BK/venv $RT && diff -rq $BK/venv $RT > /dev/null; ck $? "R RT restored from the backup (replaced venv in ${KEEP:t})"
    if [[ -e $BK/antigravity-host-files/COMPLETE ]]; then
      while read -r kind f; do
        if [[ -e $H/$f || -L $H/$f ]]; then mkdir -p $KEEP/antigravity-host-files/${f:h} && mv $H/$f $KEEP/antigravity-host-files/$f; fi
        if [[ $kind == saved ]]; then
          mkdir -p $H/${f:h} && cp -RPp $BK/antigravity-host-files/$f $H/$f
          if [[ -L $BK/antigravity-host-files/$f ]]; then
            [[ -L $H/$f && $(readlink $H/$f) == $(readlink $BK/antigravity-host-files/$f) ]]
          else
            diff -rq $BK/antigravity-host-files/$f $H/$f > /dev/null
          fi
          ck $? "R restored and diff-verified <Harness>/$f"
        else
          [[ ! -e $H/$f && ! -L $H/$f ]]; ck $? "R removed newly created <Harness>/$f (was absent before I)"
        fi
      done < $BK/antigravity-host-files/MANIFEST
    else print -r -- "  Antigravity host/plugin files: no complete backup (I stopped before the refresh); none changed"; fi
    print -r -- "  restored: $(versions) | $(<$BK/versions.txt)"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $BK/R.txt
  settle $BK/R.txt
  verdict R "none: rollback complete (restart hosts that use .venv-runtime)" "report $BK/R.txt" ;;

C)
  say "C Main, after acceptance. Dialog: none. Keeps <Harness>/tmp/728/backup."
  {
    for d in $SCR/*(N) $SCR/.*(N); do [[ ${d:t} == backup ]] && continue; chmod -R u+w $d 2>/dev/null; rm -rf $d; ck $? "C removed <Harness>/tmp/728/${d:t}"; done
    for d in $TMPP/graphtraj-728-*(N/); do if [[ -f $d/.made-by-verify-728 ]]; then chmod -R u+w $d; rm -rf $d; ck $? "C removed $d"; else print -r -- "  $d: no verify-728 mark, left alone"; fi; done
    [[ -e $BK/COMPLETE || ! -e $BK ]]; ck $? "C backup $([[ -e $BK ]] && print kept || print 'absent (adoption not run)')"
    kept; ck $? "C tmp/${(j:/backup, tmp/:)KEEP_BACKUPS}/backup still present"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee ${TMPDIR:-/tmp}/adopt-728-C.txt
  settle ${TMPDIR:-/tmp}/adopt-728-C.txt
  verdict C "none: cleanup done (backup kept until the user releases it)" "report this output to the team" ;;

*) print -r -- "usage: zsh $THIS 00|W|I|V|R|C"; exit 2 ;;
esac
