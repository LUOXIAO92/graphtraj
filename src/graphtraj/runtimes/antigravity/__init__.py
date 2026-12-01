"""Google Antigravity as an interactive Main host and as a Task-free child Runtime.

The host (``graphtraj.runtimes.antigravity.host``) serves ``subagents`` and
``tasks`` to the user's own Antigravity conversation. ``subagents create``
runs an ``antigravity`` child on the official ``agy acp`` through graftling's
child driver (``graphtraj.runtimes.antigravity.child``). Runner does not yet
dispatch an antigravity role as a Task member.
"""
from __future__ import annotations


# The Runtime name an Antigravity Main records in Main continuity and parent connections.
RUNTIME = 'antigravity'
NOT_A_TASK_MEMBER = ('Runner does not dispatch an antigravity role as a Task member yet; '
                     'use the role for a subagents create child.')
