#!/bin/zsh
[ -n "$ZSH_VERSION" ] || exec /bin/zsh "$0" "$@"
# Task 748: upgrade <Harness>/.venv-runtime (RT) offline from graphtraj 0.16.2 | graftling 0.14.6 to graphtraj 0.16.3
# (built from this Worktree's HEAD) | graftling 0.14.7 (built from <Harness>/graftling tag v0.14.7), and refresh
# workspace host/plugin files (Antigravity plugin configuration --no-sidecar, plus any existing regular workspace entry
# SKILL.md if changed). A complete, diff-verified rollback backup of RT and every pre-refresh host/plugin file goes to
# <Harness>/tmp/748/backup (refused if it exists).
# tmp/704/backup, tmp/710/backup, tmp/717/backup, tmp/728/backup, tmp/733/backup, tmp/737/backup, tmp/742/backup and
# tmp/744/backup must exist and are only listed and compared, never written; I refuses when any is missing or changed
# since 00.
# Claude host config/hooks/MCP files stay unchanged: W proves every non-entry-Skill file in `adoption_material` is
# identical to RT's (and entry Skill matches Worktree SKILL.md); V proves every Claude/Codex host config/hook/MCP file
# is unchanged since 00.
# Run one step at a time:  zsh <this file> <00|W|I|V|R|C>
#   00  Main, read only. Dialog: none. TMPDIR outside the Harness, clean Worktree at graphtraj 0.16.3 requiring
#       graftling>=0.14.7,<0.15, graftling ref v0.14.7 resolves to expected commit, RT at graphtraj 0.16.2 | graftling
#       0.14.6, tmp/{704,710,717,728,733,737,742,744}/backup present, no tmp/748/backup yet; records Harness host file
#       hashes, older backups' listings and Task ids RT reads.
#   W   Main. Dialog: none. Network: none. Builds graftling-0.14.7-py3-none-any.whl and
#       graphtraj-0.16.3-py3-none-any.whl into <Harness>/tmp/748/wheels (SHA256SUMS, COMMIT) and validates both wheels
#       together in a scratch venv seeded from RT's other packages: versions, wheel metadata requires
#       graftling>=0.14.7,<0.15 (rejects 0.14.6 and 0.15.0), pip check, packaged entry Skill and manuals equal Worktree
#       sources, 0.14.7/0.16.3 public symbols & MCP schemas (`graftling.antigravity.archive_conversation`,
#       `graftling.antigravity.delete_conversation`, `cleanup_native_session(..., conversation_endpoint=...)`,
#       `active_conversation_service`, plus retained 0.16.2 symbols), Claude adoption_material non-skill files
#       identical, Antigravity configuration_material valid. RT untouched.
#   I   THE USER in a normal Terminal (or Main under the standing exception) with no host using RT. Dialog: none.
#       Backs up RT, installs both wheels --force-reinstall --no-deps --no-index, backs up pre-refresh Antigravity
#       host/plugin files and any updated workspace entry Skill files with diff verification, runs
#       `antigravity.host configuration --project <Harness> --write --no-sidecar`, syncs existing regular workspace
#       entry Skill copies if needed, and verifies `graphtraj --version`, pip check, doctor, runtimes (`--json`),
#       `sessions clean --dry-run --json`, and refreshed configs. Prints R on failure.
#   V   Main (after I). Dialog: none. Network: none. Backup complete; RT at graphtraj 0.16.3 | graftling 0.14.7;
#       installed share/graphtraj equals wheel; .agents/plugins/graphtraj/mcp_config.json and hooks.json verified;
#       existing workspace entry Skill matches wheel; every Claude/Codex host config/hook/MCP file unchanged since 00;
#       production Task graph reads fully (YAML + --json, every 00 Task id present, details sample reads); doctor,
#       runtimes (--json), and sessions clean --dry-run --json exit 0; older backups unchanged since 00.
#   R   THE USER (no host using RT). Dialog: none. Restores RT and every backed-up host/plugin file from the backup
#       (replaced venv and files kept in backup/after-install-<time>). Run the copy in backup/tools.
#   C   Main, after acceptance. Dialog: none. Removes <Harness>/tmp/748 except backup/, and /tmp/verify-748-* only
#       with scripts/verify-748's mark. Every tmp/*/backup stays untouched.
# Rehearsal overrides (Engineer only; Main leaves them unset):
#   ADOPT748_H ADOPT748_RT ADOPT748_SCR ADOPT748_TMP ADOPT748_G ADOPT748_GREF
emulate -L zsh
setopt pipe_fail no_unset extended_glob
THIS=${0:A} SD=${0:A:h} STEP=${1:-}
if [[ -f $SD/HARNESS ]]; then H0=$(<$SD/HARNESS) WT0=$(<$SD/WORKTREE) RT0=$(<$SD/RT) SCR0=${SD:h:h}
else WT0=$(/usr/bin/env -i PATH=/usr/bin:/bin git -C $SD rev-parse --show-toplevel 2>/dev/null); H0=${WT0:h:h:h:h}; RT0=$H0/.venv-runtime; SCR0=; fi
H=${ADOPT748_H:-$H0} WT=$WT0 RT=${ADOPT748_RT:-$RT0}; SCR=${ADOPT748_SCR:-${SCR0:-$H/tmp/748}}
G=${ADOPT748_G:-$H/graftling}
TAG=${ADOPT748_GREF:-v0.14.7}
TAGCOMMIT=cd834459c012f9e193cee4f393692a1f2b51acf2
TMPP=${ADOPT748_TMP:-/tmp}
RAW=$SCR/raw BK=$SCR/backup WHEELS=$SCR/wheels
GNEW=0.14.7 PNEW=0.16.3 GOLD=0.14.6 POLD=0.16.2
KEEP_BACKUPS=(704 710 717 728 733 737 742 744)   # older rollback backups that must exist and stay unchanged
# Non-Antigravity Harness host config/hook/MCP files whose bytes must stay unchanged across 00 -> V.
OTHER_HOSTFILES=(.codex/hooks.json .codex/config.toml .graphtraj/claude-host/config.json .mcp.json .claude/settings.local.json)
# Antigravity workspace host/plugin paths refreshed by `antigravity.host configuration --write --no-sidecar`.
AG_HOSTFILES=(.graphtraj/antigravity-host/config.json .agents/plugins/graphtraj/plugin.json
              .agents/plugins/graphtraj/mcp_config.json .agents/plugins/graphtraj/hooks.json
              .agents/plugins/graphtraj/register_agentapi.py)
AGENTS_SKILL=.agents/skills/graphtraj/SKILL.md
PLUGIN=.claude/skills/graphtraj-claude-host ENTRY=.claude/skills/graphtraj HOOK=.claude/skills/graphtraj-claude-host/hooks/host_context.mjs
SAMPLE=8   # Tasks whose details V reads (spread over the stored ids)
path=($HOME/.local/bin /opt/homebrew/bin /usr/local/bin $path)
clean() { env -i HOME=$HOME USER=${USER:-} PATH=${(j.:.)path} TERM=${TERM:-xterm} TMPDIR=${TMPDIR:-/tmp} LANG=${LANG:-en_US.UTF-8} "$@"; }
gg() { clean GIT_TERMINAL_PROMPT=0 git "$@"; }
say() { print -- "\n### $*"; }
next() { print -- "\n==> next (paste as is): $*"; }
san() { sed "s#${H:A}#<Harness>#g; s#$H#<Harness>#g; s#$HOME#<HOME>#g"; }
OK=1
ck() { if [[ $1 == 0 ]]; then print -r -- "CHECK 748 $2: PASS${3:+ ($3)}"; else print -r -- "CHECK 748 $2: FAIL${3:+ ($3)}"; OK=0; fi; }
verdict() {
  if (( OK )); then print -- "\nVERDICT 748 $1: PASS"; next "$2"; return 0; fi
  print -- "\nVERDICT 748 $1: FAIL (see the FAIL and STOP lines)"; next "$3"; return 1
}
settle() { grep -qE ': FAIL|^STOP' $1 && OK=0; grep -q '^END-OF-STEP$' $1 || { print -r -- "STOP: step ended before END-OF-STEP"; OK=0; }; }
versions() { clean $RT/bin/python -I -c 'import importlib.metadata as m; print("graphtraj", m.version("graphtraj"), "| graftling", m.version("graftling"))' 2>&1; }
# Every older rollback backup's files with size and modification time (tmp/748/backup excluded); never written.
older() { local d; for d in $H/tmp/*/backup(N/); do [[ $d == $BK ]] && continue; find $d -type f -exec stat -f '%z %m %N' {} + | sort; done; }
kept() { local n; for n in $KEEP_BACKUPS; do [[ -d $H/tmp/$n/backup ]] || return 1; done; }
other_hashes() {
  local f
  for f in $OTHER_HOSTFILES; do if [[ -f $H/$f ]]; then print -r -- "$f $(shasum -a 256 $H/$f | cut -d' ' -f1)"; else print -r -- "$f absent"; fi; done
  if [[ -d $H/$PLUGIN ]]; then (cd $H && find $PLUGIN -type f ! -name .DS_Store -print0 | sort -z | xargs -0 shasum -a 256)
  else print -r -- "$PLUGIN absent"; fi
}
skill_hashes() {
  local t
  if [[ -L $H/$AGENTS_SKILL ]]; then print -r -- "$AGENTS_SKILL symlink -> $(readlink $H/$AGENTS_SKILL)"
  elif [[ -f $H/$AGENTS_SKILL ]]; then print -r -- "$AGENTS_SKILL $(shasum -a 256 $H/$AGENTS_SKILL | cut -d' ' -f1)"
  else print -r -- "$AGENTS_SKILL absent"; fi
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
  out=$(cd $H && clean $RT/bin/graphtraj runtimes --json 2>&1); r=$?
  if (( r == 0 )); then
    clean $RT/bin/python -I -c 'import json, sys; d = json.loads(sys.stdin.read()); assert "project" in d and "runtimes" in d' <<< "$out"
    r=$?
  fi
  ck $r "$1 graphtraj runtimes --json in <Harness> emits valid JSON"
  out=$(cd $H && clean $RT/bin/graphtraj sessions clean --dry-run --json 2>&1); r=$?
  if (( r == 0 )); then
    clean $RT/bin/python -I -c 'import json, sys; d = json.loads(sys.stdin.read()); assert d["mode"] == "dry_run" and "summary" in d and "skipped_protected" in d' <<< "$out"
    r=$?
  fi
  ck $r "$1 graphtraj sessions clean --dry-run --json in <Harness> emits valid JSON"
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
# Verify Antigravity hooks.json and mcp_config.json on disk match refreshed configuration_material.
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
    v=$(gg -C $G rev-parse "$TAG^{commit}" 2>&1); [[ $v == $TAGCOMMIT ]]; ck $? "00 graftling ref $TAG resolves to ${TAGCOMMIT[1,8]}" "found ${v[1,12]}"
    kept; ck $? "00 the older backups tmp/${(j:/backup, tmp/:)KEEP_BACKUPS}/backup exist (never touched)"
    print -r -- "  older backups (never touched): $(print -r -- $H/tmp/*/backup(N/) | san)"
    older > $RAW/backups-00.txt
    [[ -x $RT/bin/python && -x $RT/bin/graphtraj && -x $RT/bin/graphtraj-mcp ]]; ck $? "00 RT has python, graphtraj, graphtraj-mcp"
    v=$(versions); [[ $v == "graphtraj $POLD | graftling $GOLD" ]]; ck $? "00 RT is graphtraj $POLD | graftling $GOLD" "$v"
    [[ ! -e $BK ]]; ck $? "00 no backup at <Harness>/tmp/748/backup yet"
    other_hashes > $RAW/other-hostfiles-00.txt
    skill_hashes > $RAW/skill-files-00.txt
    ag_hashes > $RAW/ag-hostfiles-00.txt
    cat $RAW/other-hostfiles-00.txt $RAW/skill-files-00.txt $RAW/ag-hostfiles-00.txt > $RAW/hostfiles-00.txt
    print -r -- "  non-Antigravity host config/hook/MCP files recorded ($(wc -l < $RAW/other-hostfiles-00.txt | tr -d ' ') lines):"; san < $RAW/other-hostfiles-00.txt | sed 's/^/    /'
    print -r -- "  workspace entry Skill files recorded ($(wc -l < $RAW/skill-files-00.txt | tr -d ' ') lines):"; san < $RAW/skill-files-00.txt | sed 's/^/    /'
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
    WTMP=${${TMPDIR:-/tmp}:A}/adopt-748-W-$$; rm -rf $WTMP; mkdir -p $WTMP/src $WTMP/gsrc; trap "rm -rf '$WTMP'" EXIT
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
try:
    from packaging.requirements import Requirement
except ImportError:
    from pip._vendor.packaging.requirements import Requirement
src, want, gwant = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
assert (m.version('graphtraj'), m.version('graftling')) == (want, gwant), (m.version('graphtraj'), m.version('graftling'))
greqs = [Requirement(r) for r in (m.requires('graphtraj') or []) if Requirement(r).name == 'graftling']
assert len(greqs) == 1, greqs
spec = greqs[0].specifier
assert spec.contains(gwant) and not spec.contains('0.14.6') and not spec.contains('0.15.0'), str(greqs[0])
import graftling
import graftling.antigravity as gag
assert 'cleanup_native_session' in graftling.__all__ and callable(graftling.cleanup_native_session)
assert 'conversation_endpoint' in inspect.signature(graftling.cleanup_native_session).parameters
assert 'archive_conversation' in gag.__all__ and callable(gag.archive_conversation)
assert 'delete_conversation' in gag.__all__ and callable(gag.delete_conversation)
from graphtraj.runtimes.antigravity import host as ag_host
assert callable(ag_host.active_conversation_service)
assert ag_host.archive_conversation is gag.archive_conversation
assert not hasattr(ag_host, 'cleanup_endpoint_kwargs')
from graphtraj.execution.main_finalize_quiet import MAX_IDENTICAL_PREFILTER_WAKEUPS
from graphtraj.execution.runner_models import PUBLIC_ERROR_CODES
from graphtraj.execution.runner_status import has_active_alias_mapping, read_retired_alias_mapping
from graphtraj.execution.session_cleanup import SUPPORTED_RUNTIMES, clean_native_sessions
from graphtraj.interfaces.tools import TOOLS
assert 'undecided-submission' in PUBLIC_ERROR_CODES
assert MAX_IDENTICAL_PREFILTER_WAKEUPS == 2
assert callable(has_active_alias_mapping) and callable(read_retired_alias_mapping)
assert callable(clean_native_sessions) and len(SUPPORTED_RUNTIMES) == 5
assert 'session_cleanup' in TOOLS
sc_props = set(TOOLS['session_cleanup'].input_schema['properties'])
assert {'apply', 'runtimes'} <= sc_props, sc_props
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
print(f'graphtraj {want} ({greqs[0]}, rejects 0.14.6 & 0.15.0) graftling {gwant}; 0.14.7/0.16.3 public symbols & MCP schemas verified; {count} packaged entry Skill/manual files equal the Worktree')
EOF
); ck $? "W versions, wheel metadata (>=0.14.7,<0.15), 0.14.7/0.16.3 public symbols/schemas, packaged entry Skill and manuals" "$v"
    v=$(clean $WTMP/venv/bin/python -m pip check --disable-pip-version-check 2>&1); ck $? "W pip check" "${v[1,100]}"
    # Compare Claude host adoption_material between RT (0.16.2) and scratch venv (0.16.3):
    # every hook/MCP/config file must be identical; only entry SKILL.md + .graphtraj-managed may differ.
    clean $RT/bin/python -I -c "$MATERIAL" $WTMP/material-root $WTMP/material-old.json \
      && clean $WTMP/venv/bin/python -I -c "$MATERIAL" $WTMP/material-root $WTMP/material-new.json; ck $? "W Claude host material computed by RT ($POLD) and the scratch venv ($PNEW)"
    v=$(clean $WTMP/venv/bin/python -I - $WTMP/material-old.json $WTMP/material-new.json $WTMP/src/skills/graphtraj/SKILL.md <<'EOF'
import hashlib, json, sys
from pathlib import Path
old = json.load(open(sys.argv[1]))
new = json.load(open(sys.argv[2]))
skill_text = Path(sys.argv[3]).read_text(encoding='utf-8')
assert set(old) == set(new), (set(old) ^ set(new))
changed = sorted(k for k in new if old[k] != new[k])
allowed = {'/.claude/skills/graphtraj/SKILL.md', '/.claude/skills/graphtraj/.graphtraj-managed'}
unexpected = [k for k in changed if k not in allowed]
assert not unexpected, f'unexpected Claude host material changes: {unexpected}'
assert new['/.claude/skills/graphtraj/SKILL.md'] == skill_text
assert new['/.claude/skills/graphtraj/.graphtraj-managed'].strip() == hashlib.sha256(skill_text.encode('utf-8')).hexdigest()
print(f'{len(new)} files checked; non-skill hook/MCP/config files identical ({len(new) - len(changed)}); changed: {", ".join(changed) or "none"}')
EOF
); ck $? "W Claude host hook/MCP/config material identical; entry Skill diff matches Worktree SKILL.md" "$v"
    # Prove Antigravity configuration_material produces normalized mcp_config.json env.PATH and PreToolUse timeout 60.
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
    [[ ! -e $BK ]] || { print -r -- "STOP: <Harness>/tmp/748/backup exists; a backup is never overwritten"; exit 1; }
    kept || { print -r -- "STOP: one of tmp/${(j:/backup, tmp/:)KEEP_BACKUPS}/backup is missing; they must stay as they are"; exit 1; }
    [[ -f $RAW/backups-00.txt ]] || { print -r -- "STOP: run 00 first (no listing of the older backups)"; exit 1; }
    older > $RAW/backups-I.txt; cmp -s $RAW/backups-00.txt $RAW/backups-I.txt || { print -r -- "STOP: an older tmp/*/backup changed since 00; report it, nothing installed"; exit 1; }
    [[ -z $(gg -C $WT status --porcelain) ]] || { print -r -- "STOP: Worktree not clean"; exit 1; }
    T=$(gg -C $WT rev-parse HEAD) GT=$(gg -C $G rev-parse "$TAG^{commit}")
    [[ $(<$WHEELS/COMMIT) == "graftling $GT"$'\n'"graphtraj $T" ]] 2>/dev/null || { print -r -- "STOP: wheels/COMMIT does not match HEAD and $TAG; run W"; exit 1; }
    (cd $WHEELS && shasum -a 256 -c SHA256SUMS > /dev/null 2>&1) || { print -r -- "STOP: SHA256SUMS check failed; run W"; exit 1; }
    { grep -q 'entry Skill diff matches Worktree SKILL.md: PASS' $RAW/W.txt && grep -q 'mcp_config.json env.PATH and PreToolUse timeout 60: PASS' $RAW/W.txt && ! grep -qE ': FAIL|^STOP' $RAW/W.txt; } 2>/dev/null \
      || { print -r -- "STOP: W did not pass cleanly; run W"; exit 1; }
    GW=($WHEELS/graftling-$GNEW-py3-none-any.whl(N)) PW=($WHEELS/graphtraj-$PNEW-py3-none-any.whl(N))
    (( $#GW == 1 && $#PW == 1 )) || { print -r -- "STOP: expected graftling-$GNEW and graphtraj-$PNEW wheels"; exit 1; }
    [[ $(versions) == "graphtraj $POLD | graftling $GOLD" ]] || { print -r -- "STOP: RT is not graphtraj $POLD | graftling $GOLD: $(versions)"; exit 1; }
    ck 0 "I pre-install checks (backup absent, older backups unchanged, clean Worktree, wheels = $T / ${GT[1,12]}, SHA256 ok, RT at $POLD | $GOLD)"
    mkdir -p $BK/tools && chmod 700 $BK
    cp -p $THIS $BK/tools/steps.zsh; print -r -- $H > $BK/tools/HARNESS; print -r -- $WT > $BK/tools/WORKTREE; print -r -- $RT > $BK/tools/RT
    print -r -- "before: $(versions)" > $BK/versions.txt
    cp -Rp $RT $BK/venv && diff -rq $RT $BK/venv > /dev/null; ck $? "I RT copied and diff-verified at <Harness>/tmp/748/backup/venv"
    (( OK )) || { print -r -- "STOP: backup failed; RT untouched"; exit 1; }
    touch $BK/COMPLETE $RAW/I.started
    clean $RT/bin/python -m pip install --force-reinstall --no-deps --no-index --disable-pip-version-check --no-cache-dir -q $GW[1] $PW[1]; ck $? "I installed ${GW[1]:t} and ${PW[1]:t} (--force-reinstall --no-deps --no-index)"
    v=$(clean $RT/bin/python -m pip check --disable-pip-version-check 2>&1); ck $? "I pip check" "${v[1,100]}"
    v=$(versions); [[ $v == "graphtraj $PNEW | graftling $GNEW" ]]; ck $? "I RT is graphtraj $PNEW | graftling $GNEW" "$v"
    # Preview the Antigravity workspace files and any managed workspace entry Skill files to be refreshed, back them up with diff verification, then refresh.
    (cd $H && clean $RT/bin/python -P -m graphtraj.runtimes.antigravity.host configuration --project $H --no-sidecar > $RAW/I-ag-preview.json 2> $RAW/I-ag-preview.err); ck $? "I Antigravity host configuration preview (--no-sidecar)" "$(san < $RAW/I-ag-preview.err | tr '\n' ' ' | cut -c1-160)"
    rel=(${(f)"$(clean $RT/bin/python -I -c 'import json, sys; h = sys.argv[1].rstrip("/") + "/"; print("\n".join(sorted(k[len(h):] for k in json.load(open(sys.argv[2])) if k.startswith(h))))' ${H:A} $RAW/I-ag-preview.json)"})
    skill_targets=()
    if [[ -f $H/$AGENTS_SKILL && ! -L $H/$AGENTS_SKILL ]]; then skill_targets+=$AGENTS_SKILL; fi
    if [[ -d $H/$ENTRY && ! -L $H/$ENTRY && -f $H/$ENTRY/.graphtraj-managed ]]; then
      if clean $RT/bin/python -I -c 'from pathlib import Path; import sys; from graphtraj.runtimes.claude.host import managed_entry_skill; sys.exit(0 if managed_entry_skill(Path(sys.argv[1])) else 1)' $H/$ENTRY; then
        skill_targets+=($ENTRY/SKILL.md $ENTRY/.graphtraj-managed)
      fi
    fi
    print -r -- "  Antigravity refresh writes: ${rel[*]}"
    print -r -- "  Workspace entry Skill refresh targets: ${skill_targets[*]:-none}"
    tops=(); for f in $AG_HOSTFILES $rel $skill_targets; do (( ${tops[(Ie)$f]} )) || tops+=$f; done
    mkdir -p $BK/host-files; : > $BK/host-files/MANIFEST
    for f in $tops; do
      if [[ -e $H/$f || -L $H/$f ]]; then mkdir -p $BK/host-files/${f:h} && cp -RPp $H/$f $BK/host-files/$f && print -r -- "saved $f" >> $BK/host-files/MANIFEST
      else print -r -- "absent $f" >> $BK/host-files/MANIFEST; fi
    done
    bad=0; for f in ${(f)"$(grep '^saved ' $BK/host-files/MANIFEST | cut -c7- || true)"}; do
      [[ -n $f ]] || continue
      if [[ -L $H/$f ]]; then [[ -L $BK/host-files/$f && $(readlink $H/$f) == $(readlink $BK/host-files/$f) ]] || bad=1
      else diff -rq $H/$f $BK/host-files/$f > /dev/null || bad=1; fi
    done
    nsaved=$(grep -c '^saved ' $BK/host-files/MANIFEST || true)
    nabsent=$(grep -c '^absent ' $BK/host-files/MANIFEST || true)
    (( ! bad )); ck $? "I host/plugin/entry-Skill files backed up ($nsaved saved, $nabsent absent)"
    (( OK )) || { print -r -- "STOP: host/plugin backup failed; no refresh written"; exit 1; }
    touch $BK/host-files/COMPLETE
    (cd $H && clean $RT/bin/python -P -m graphtraj.runtimes.antigravity.host configuration --project $H --write --no-sidecar > $RAW/I-ag-write.json 2> $RAW/I-ag-write.err); ck $? "I Antigravity host configuration refreshed (--write --no-sidecar)" "$(san < $RAW/I-ag-write.err | tr '\n' ' ' | cut -c1-160)"
    if (( $#skill_targets )); then
      v=$(clean $RT/bin/python -I - $H ${skill_targets[*]} <<'EOF'
import hashlib, sys
from pathlib import Path
from graphtraj.runtimes.claude.host import installed_entry_skill
root = Path(sys.argv[1]).resolve()
targets = sys.argv[2:]
src = installed_entry_skill()
data = src.read_bytes()
digest = hashlib.sha256(data).hexdigest() + '\n'
updated = []
for rel in targets:
    path = root / rel
    if rel.endswith('.graphtraj-managed'):
        path.write_text(digest, encoding='utf-8')
    else:
        path.write_bytes(data)
    updated.append(rel)
print('updated: ' + ', '.join(updated))
EOF
      ); ck $? "I workspace entry Skill files synced to installed $PNEW SKILL.md" "$v"
    fi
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
    [[ -e $BK/COMPLETE && -e $BK/host-files/COMPLETE ]]; ck $? "V backup complete at <Harness>/tmp/748/backup (venv and host/plugin/entry-Skill files)"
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
    if [[ -f $H/$AGENTS_SKILL && ! -L $H/$AGENTS_SKILL ]]; then
      clean $RT/bin/python -I -c 'from pathlib import Path; import sys; from graphtraj.runtimes.claude.host import installed_entry_skill; assert Path(sys.argv[1]).read_bytes() == installed_entry_skill().read_bytes()' $H/$AGENTS_SKILL
      ck $? "V <Harness>/$AGENTS_SKILL matches installed $PNEW SKILL.md"
    fi
    other_hashes > $RAW/other-hostfiles-V.txt
    diff $RAW/other-hostfiles-00.txt $RAW/other-hostfiles-V.txt | san; ck $? "V every non-Antigravity Harness host config/hook/MCP file (Claude, Codex) unchanged since 00 ($(wc -l < $RAW/other-hostfiles-V.txt | tr -d ' ') lines)"
    if [[ -f $H/.graphtraj/claude-host/config.json ]]; then
      grep -q "on('tool.run'" $H/$HOOK; ck $? "V $HOOK still has on('tool.run'"
      clean node --check $H/$HOOK; ck $? "V node --check $HOOK"
      clean $RT/bin/python -I -c 'import json, sys; c = json.load(open(sys.argv[1])); s = json.load(open(sys.argv[2]))["env"]; m = json.load(open(sys.argv[3]))["mcpServers"]["graphtraj"]; assert s["GRAFTLING_CLAUDE_HOST_PYTHON"] == m["command"] == sys.argv[4], (s, m); assert c["claude"], c' \
        $H/.graphtraj/claude-host/config.json $H/.claude/settings.local.json $H/.mcp.json $RT/bin/python 2>&1 | san; ck $? "V settings env and .mcp.json still name RT's python; config.json names a Claude Code"
    else
      [[ -n ${ADOPT748_H:-} ]]; ck $? "V Claude host material present" "$([[ -n ${ADOPT748_H:-} ]] && print 'absent in this rehearsal Harness' || print 'absent in the production Harness')"
    fi
    # The production Task graph through the upgraded RT: full view (YAML + --json), every 00 id, details of a sample.
    graph_ids V > $RAW/ids-V.txt; r=$?
    ck $r "V graphtraj task graph --view full in <Harness> exits 0 and parses" "$(wc -l < $RAW/ids-V.txt | tr -d ' ') Tasks; stderr: $(head -c 160 $RAW/graph-V.err | tr '\n' ' ' | san)"
    missing=$(comm -23 $RAW/ids-00.txt $RAW/ids-V.txt | tr '\n' ' '); [[ -z $missing ]]; ck $? "V every Task id read in 00 is read now" "missing: ${missing:-none}"
    (cd $H && clean $RT/bin/graphtraj task graph --json > $RAW/graph-current.json 2>&1); r=$?
    if (( r == 0 )); then
      clean $RT/bin/python -I -c 'import json, sys; g = json.load(open(sys.argv[1])); assert "tasks" in g and g["schema_version"] == 2' $RAW/graph-current.json
      r=$?
    fi
    ck $r "V graphtraj task graph --json (default view) exits 0 and emits valid JSON"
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
      (cd $H && clean $RT/bin/graphtraj task graph --view full --details $id --json > $RAW/details-$id.json 2>&1); r=$?
      d=$(clean $RT/bin/python -I -c 'import json, sys; d = json.load(open(sys.argv[1]))["details"][sys.argv[2]]; assert d["body"] is not None and isinstance(d["dependency_artifacts"], dict), d; print("status", d["status"], "dependencies", d["dependencies"])' $RAW/details-$id.json $id 2>&1 | tail -1)
      ck $(( r || $? )) "V details of Task $id read (--json)" "exit $r; ${d[1,200]}"
    done
    cli_checks V
    older > $RAW/backups-V.txt; cmp -s $RAW/backups-00.txt $RAW/backups-V.txt; ck $? "V older tmp/*/backup (tmp/${(j:/backup, tmp/:)KEEP_BACKUPS}/backup included) unchanged since 00 ($(wc -l < $RAW/backups-00.txt | tr -d ' ') listed files)"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $RAW/V.txt
  settle $RAW/V.txt
  verdict V "zsh $WT/scripts/verify-748/steps.zsh preflight    (Main; report $RAW/V.txt first. Backup kept; rollback: zsh $BK/tools/steps.zsh R)" "zsh $BK/tools/steps.zsh R    (if rollback is needed; report $RAW/V.txt)" ;;

R)
  say "R THE USER (no host using .venv-runtime). Dialog: none."
  {
    [[ -e $BK/COMPLETE ]] || { print -r -- "STOP: no complete backup"; exit 1; }
    KEEP=$BK/after-install-$(date +%Y%m%dT%H%M%S); mkdir -p $KEEP/host-files
    mv $RT $KEEP/venv && cp -Rp $BK/venv $RT && diff -rq $BK/venv $RT > /dev/null; ck $? "R RT restored from the backup (replaced venv in ${KEEP:t})"
    if [[ -e $BK/host-files/COMPLETE ]]; then
      while read -r kind f; do
        if [[ -e $H/$f || -L $H/$f ]]; then mkdir -p $KEEP/host-files/${f:h} && mv $H/$f $KEEP/host-files/$f; fi
        if [[ $kind == saved ]]; then
          mkdir -p $H/${f:h} && cp -RPp $BK/host-files/$f $H/$f
          if [[ -L $BK/host-files/$f ]]; then
            [[ -L $H/$f && $(readlink $H/$f) == $(readlink $BK/host-files/$f) ]]
          else
            diff -rq $BK/host-files/$f $H/$f > /dev/null
          fi
          ck $? "R restored and diff-verified <Harness>/$f"
        else
          [[ ! -e $H/$f && ! -L $H/$f ]]; ck $? "R removed newly created <Harness>/$f (was absent before I)"
        fi
      done < $BK/host-files/MANIFEST
    else print -r -- "  Host/plugin files: no complete backup (I stopped before the refresh); none changed"; fi
    print -r -- "  restored: $(versions) | $(<$BK/versions.txt)"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee $BK/R.txt
  settle $BK/R.txt
  verdict R "none: rollback complete (restart hosts that use .venv-runtime)" "report $BK/R.txt" ;;

C)
  say "C Main, after acceptance. Dialog: none. Keeps <Harness>/tmp/748/backup."
  {
    for d in $SCR/*(N) $SCR/.*(N); do [[ ${d:t} == backup ]] && continue; chmod -R u+w $d 2>/dev/null; rm -rf $d; ck $? "C removed <Harness>/tmp/748/${d:t}"; done
    for d in $TMPP/verify-748-*(N/); do if [[ -f $d/.made-by-verify-748 ]]; then chmod -R u+w $d; rm -rf $d; ck $? "C removed $d"; else print -r -- "  $d: no verify-748 mark, left alone"; fi; done
    [[ -e $BK/COMPLETE || ! -e $BK ]]; ck $? "C backup $([[ -e $BK ]] && print kept || print 'absent (adoption not run)')"
    kept; ck $? "C tmp/${(j:/backup, tmp/:)KEEP_BACKUPS}/backup still present"
    print -r -- "END-OF-STEP"
  } 2>&1 | tee ${TMPDIR:-/tmp}/adopt-748-C.txt
  settle ${TMPDIR:-/tmp}/adopt-748-C.txt
  verdict C "none: cleanup done (backup kept until the user releases it)" "report this output to the team" ;;

*) print -r -- "usage: zsh $THIS 00|W|I|V|R|C"; exit 2 ;;
esac
