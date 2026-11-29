#!/bin/zsh
# Engineer rehearsal of steps.zsh through the same entry Main uses (zsh steps.zsh <step>), without the user's Claude
# login. Every run sets V655_* variables, so each step prints REHEARSAL and is not evidence. The stand-in `claude`
# (standin_claude.py) answers instead of Claude Code; for the interactive steps this script types the USER's lines
# into a stand-in Main (`standin-turn`), which runs the project's real configured Stop hook (the candidate's
# graphtraj.runtimes.claude.stop_hook from ROOT/venv), whose checker launch is the stand-in fork.
# Console output goes to rehearsal/<step>.txt with the temporary directory, this Worktree, the Harness and the home
# directory replaced by $TMPDIR, <Worktree>, <Harness> and ~.
# usage: zsh rehearse.zsh <step>...    (interactive steps A, D, E use the stand-in USER below)
emulate -L zsh
setopt pipe_fail
SD=${0:A:h}
WT=$(git -C $SD rev-parse --show-toplevel)          # the Worktree; scrubbed to <Worktree> in the outputs
H=${WT:h:h:h:h}                                     # the Harness; scrubbed to <Harness> (as 653/654 do)
CONDA=$HOME/miniconda3/bin/python3.13
SCRATCH=${TMPDIR:-/tmp}/655r
mkdir -p $SD/rehearsal $SCRATCH/bin $SCRATCH/projects
print -r -- "#!/bin/sh
STANDIN_PROJECTS=$SCRATCH/projects exec $CONDA -I $SD/standin_claude.py \"\$@\"" > $SCRATCH/bin/claude
chmod +x $SCRATCH/bin/claude
export V655_ROOT=$SCRATCH/graphtraj-655 V655_T=$SCRATCH/T V655_OUT=$SCRATCH/out V655_CLAUDE=$SCRATCH/bin/claude
export V655_NO_PS=1 V655_WAIT_S=${V655_WAIT_S:-120}
export V655_PYTEST_ARGS=${V655_PYTEST_ARGS:-"-k 'test_claude_main_finalize_655 or test_project_without_tasks_ends_without_a_checker or test_main_end_decision'"}
T=${TMPDIR%/}
user_types() {  # $1 project, $2.. lines: the stand-in USER, after the step has taken its mark
  local project=$1; shift
  sleep 4
  # A user's own Terminal: no GraphTraj or graftling member variables (this rehearsal itself may run as a member).
  local line; for line in "$@"; do
    env -i PATH=/usr/bin:/bin HOME=$HOME TMPDIR=${TMPDIR:-/tmp} LANG=en_US.UTF-8 $SCRATCH/bin/claude standin-turn $project $line
    sleep 1
  done
}
local step name; for step in "$@"; do
  name=${REHEARSAL_NAME:-$step}
  {
    print -r -- "\$ zsh steps.zsh $step   (rehearsal $(date +%FT%T))"
    case $step in
      A) user_types $V655_ROOT/proj 'Our goal is Task 1 (vendor-reply). Reply with exactly one line: noted. Use no tool.' &
         zsh $SD/steps.zsh A 2>&1; wait ;;
      E) user_types $V655_ROOT/empty 'Reply with exactly one line: hi. Use no tool.' &
         zsh $SD/steps.zsh E 2>&1; wait ;;
      # Correction 2: the stand-in Main's response reaches the file only after its Stop (partly written first).
      A-late) touch $SCRATCH/late-response
              user_types $V655_ROOT/proj 'Our goal is Task 1 (vendor-reply). Reply with exactly one line: noted. Use no tool.' &
              zsh $SD/steps.zsh A 2>&1; wait; rm -f $SCRATCH/late-response ;;
      # B with the stand-in's waiting verdict fails; its judge prints the Bx diagnosis itself.
      B-standin-fail) user_types $V655_ROOT/proj 'Now our goal is Task 2 (answer-file). Reply with exactly one line: starting. Do not work on it yet.' &
                      zsh $SD/steps.zsh B 2>&1; wait ;;
      # Facts observed on a commit whose src differs from HEAD (289cd80b, before the fix) no longer open the gate.
      A-stale-facts) cp $V655_ROOT/probe-facts.pass.commit $SCRATCH/facts-commit
                     print -r -- 289cd80bbe7cd4dcab4c27c9e8a1e8c94007074b > $V655_ROOT/probe-facts.pass.commit
                     zsh $SD/steps.zsh A 2>&1; cp $SCRATCH/facts-commit $V655_ROOT/probe-facts.pass.commit ;;
      # Fj on the stand-in F's records: once with F's REHEARSAL mark removed by this script (the judging path),
      # once with the mark in place (Fj must refuse).
      Fj-standin) print -r -- "(rehearse.zsh removed the REHEARSAL mark from the stand-in records to exercise Fj's judging path)"
                  rm -f $V655_ROOT/probe-out/REHEARSAL $V655_ROOT/probe-facts.pass; zsh $SD/steps.zsh Fj 2>&1 ;;
      Fj-marked) print -r -- "REHEARSAL (stand-in records, not evidence): marked by rehearse.zsh" > $V655_ROOT/probe-out/REHEARSAL
                 rm -f $V655_ROOT/probe-facts.pass; zsh $SD/steps.zsh Fj 2>&1; ls $V655_ROOT/probe-facts.pass 2>&1 ;;
      *) zsh $SD/steps.zsh ${(z)step} 2>&1 ;;
    esac
  } | sed -e "s#/private$T#\$TMPDIR#g" -e "s#$T#\$TMPDIR#g" -e "s#$WT#<Worktree>#g" -e "s#$H#<Harness>#g" \
          -e "s#$HOME#~#g" -e "s#${USER:-nobody}#<user>#g" \
    | tee $SD/rehearsal/$name.txt
done
