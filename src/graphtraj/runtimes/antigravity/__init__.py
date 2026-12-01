"""Google Antigravity as an interactive Main host and as a child Runtime on ``agy acp``.

The host (``graphtraj.runtimes.antigravity.host``) serves ``subagents`` and
``tasks`` to the user's own Antigravity conversation. Runner members and
``subagents create`` children run the official ``agy acp`` through graftling's
driver (``adapter``, ``managed_session``, ``child``).
"""
from __future__ import annotations


# The Runtime name an Antigravity Main records in Main continuity and parent connections.
RUNTIME = 'antigravity'
