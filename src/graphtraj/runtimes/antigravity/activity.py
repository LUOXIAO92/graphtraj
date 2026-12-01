"""Readable antigravity member records: graftling's Session archive of agy's turns.

agy writes no Trace a reader could follow, so a member's records are the
Session v5 events graftling archives for it in the project's data root.
"""
from __future__ import annotations

from pathlib import Path


def member_source(root: Path, session: str) -> Path:
    """The Session archive file holding agy Session ``session``'s events in project ``root``."""
    from graftling.sessions import archive_path
    from graphtraj.interfaces.agents import swarm_root

    return archive_path(swarm_root(root), f'antigravity:{session}')


def project(record: dict, context: dict) -> list[dict]:
    """Read one archived event.

    graftling archives agy's turns with the event shapes DSH's records have
    (``user/message``, ``assistant/message`` with ``usage``, ``tool/call``,
    ``tool/result``, ``turn/start``, ``turn/end``) and the same usage names, so
    DSH's reading applies; the archive's header line yields nothing.
    """
    from graphtraj.runtimes.dsh.activity import project as read_event

    return read_event(record, context)
