#!/bin/zsh
# Engineer rehearsal of steps.zsh through the same entry Main uses (zsh steps.zsh <step>), from an empty directory,
# without the user's Claude login. Every run sets V661_* variables, so each step prints REHEARSAL and is not
# evidence. The stand-in `claude` (standin_claude.py) answers 00's `claude -p`; for C and F this script plays the
# USER: after the step has taken its mark it runs `claude standin-turn <project> <step>`, which calls the real
# candidate MCP server from the project's .mcp.json and writes native-like transcript records where the step reads.
# All turns (C-base, C, F, F-untimed) append to ONE session transcript, as the USER's one open session does, so each
# judge must count only the calls timed after its own mark. Each turn also writes untimed api-request-blob and
# last-prompt records, as the real session did (correction 2); Cj re-judges C's retained mark; C-14417762 runs
# correction 1's judge on that layout (it FAILs, as Main's real C did).
# Console output goes to rehearsal/<step>.txt with the temporary directory, this Worktree, the Harness and the home
# directory replaced by $TMPDIR, <Worktree>, <Harness> and ~.
# usage: zsh rehearse.zsh <step>...
emulate -L zsh
setopt pipe_fail no_bg_nice
SD=${0:A:h}
WT=$(git -C $SD rev-parse --show-toplevel)
H=${WT:h:h:h:h}
CONDA=$HOME/miniconda3/bin/python3.13
SCRATCH=${REHEARSE_SCRATCH:-${TMPDIR:-/tmp}/661r}   # must be absent or empty for a run from scratch
mkdir -p $SD/rehearsal $SCRATCH/bin
print -r -- "#!/bin/sh
STANDIN_HOME=$SCRATCH/claude-home exec $CONDA -I $SD/standin_claude.py \"\$@\"" > $SCRATCH/bin/claude
chmod +x $SCRATCH/bin/claude
export V661_ROOT=$SCRATCH/graphtraj-661 V661_T=$SCRATCH/T V661_OUT=$SCRATCH/out V661_CLAUDE=$SCRATCH/bin/claude
export V661_CLAUDE_HOME=$SCRATCH/claude-home V661_NO_PS=1 V661_WAIT_S=${V661_WAIT_S:-120}
export V661_PYTEST_ARGS=${V661_PYTEST_ARGS:-"-k 'test_current_view or test_hot_read_uses_the_index'"}
T=${TMPDIR%/}
user_types() {  # $1 step: the stand-in USER, after the step has taken its mark
  sleep 4
  env -i PATH=/usr/bin:/bin HOME=$HOME TMPDIR=${TMPDIR:-/tmp} LANG=en_US.UTF-8 STANDIN_UNTIMED=${STANDIN_UNTIMED:-} \
    $SCRATCH/bin/claude standin-turn $V661_ROOT/proj $1
}
local step; for step in "$@"; do
  {
    print -r -- "\$ zsh steps.zsh $step   (rehearsal $(date +%FT%T))"
    case $step in
      C|F) user_types $step & zsh $SD/steps.zsh $step 2>&1; wait ;;
      # The base code's MCP server (REHEARSE_BASE_MCP: graphtraj-mcp of a venv holding b14dd41a) answers C instead
      # of the candidate's: the judge must FAIL. The project's .mcp.json is restored afterwards.
      C-base) M=$V661_ROOT/proj/.mcp.json; cp $M $SCRATCH/mcp.json.saved
              print -r -- "{\"mcpServers\": {\"graphtraj\": {\"command\": \"$REHEARSE_BASE_MCP\", \"args\": []}}}" > $M
              print -r -- "(rehearse.zsh: .mcp.json now names the BASE server $REHEARSE_BASE_MCP)"
              user_types C & zsh $SD/steps.zsh C 2>&1; wait; cp $SCRATCH/mcp.json.saved $M ;;
      # 14417762's judge (correction 1, which Main's real C ran) on C's retained mark in this layout: it takes the
      # untimed api-request-blob copy for a call and FAILs, as the real C did.
      C-14417762) git -C $WT show 14417762:scripts/verify-661/x661.py > $SCRATCH/x661-14417762.py
                  print -r -- "\$ (14417762's x661.py) judge C <claude home> <proj> marks/C.mark"
                  env -i PATH=/usr/bin:/bin HOME=$HOME LANG=en_US.UTF-8 $V661_ROOT/venv/bin/python -I \
                    $SCRATCH/x661-14417762.py judge C $V661_CLAUDE_HOME $V661_ROOT/proj $V661_ROOT/marks/C.mark \
                    $SCRATCH/judge-14417762 2>&1 ;;
      # The stand-in writes F's ASSISTANT tool_use record without a timestamp: the judge must name it and FAIL.
      F-untimed) (STANDIN_UNTIMED=1 user_types F) & zsh $SD/steps.zsh F 2>&1; wait ;;
      *) zsh $SD/steps.zsh ${(z)step} 2>&1 ;;
    esac
  } | sed -e "s#/private$T#\$TMPDIR#g" -e "s#$T#\$TMPDIR#g" -e "s#$WT#<Worktree>#g" -e "s#$H#<Harness>#g" \
          -e "s#$HOME#~#g" -e "s#${USER:-nobody}#<user>#g" \
          -e 's#(names only): .*#(names only): <names in the rehearsing environment, not recorded>#' \
    | tee $SD/rehearsal/$step.txt
done
