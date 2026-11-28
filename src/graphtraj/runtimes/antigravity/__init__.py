"""Google Antigravity as an interactive Main host only; never a child Runtime.

The host (``graphtraj.runtimes.antigravity.host``) serves ``subagents`` and
``tasks`` to the user's own Antigravity conversation. Roles, inline roles and
Runtime connections that name ``antigravity`` are refused before anything is
created or started.
"""
from __future__ import annotations


# The Runtime name an Antigravity Main records in Main continuity and parent connections.
RUNTIME = 'antigravity'
HOST_ONLY = ('Google Antigravity is supported only as an interactive Main host '
             '(graphtraj.runtimes.antigravity); GraphTraj never starts it as a child Runtime, '
             'and no setting changes that.')


def is_antigravity(name: object) -> bool:
    """Whether ``name`` names Antigravity, in any letter case."""
    return isinstance(name, str) and name.casefold() == RUNTIME
