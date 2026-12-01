"""Antigravity child roles: a role's settings for graftling's ``agy acp`` child driver.

graftling owns the driver, the ACP protocol and the validation of its host
settings (``executable``, ``mode``, ``sandbox``, ``add_dirs``). GraphTraj only
maps a role onto them: the role's ``antigravity`` mapping is passed as those
settings, and its ``model`` and ``reasoning_effort`` as the create's selection.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from graftling import AgentsError

# Role fields that agy acp has no channel for, so a role setting them is refused
# rather than started without them.
UNAPPLIED_FIELDS = ('instructions', 'system_prompt', 'developer_prompt',
                    'base_url', 'api_key_env', 'codex', 'pi', 'claude')


def host_settings(preset: Any) -> dict:
    """Return graftling's ``runtimes.antigravity`` settings for an antigravity role.

    Parameters
    ----------
    preset
        A resolved :class:`~graphtraj.configuration.project_roles.RolePreset`
        whose ``runtime`` is ``antigravity``.

    Raises
    ------
    AgentsError
        ``invalid-config`` for a role field agy cannot apply: authored role
        text, a key or endpoint, another Runtime's settings, a read-only
        Worktree (agy has no read-only mode) or a model in the
        ``antigravity`` mapping (the role's ``model`` names it).
    """
    given = [field for field in UNAPPLIED_FIELDS if getattr(preset, field)]
    if preset.worktree_access == 'read':
        given.append('worktree_access: read')
    settings = dict(preset.antigravity or {})
    if 'model' in settings:
        given.append('antigravity.model (use the role\'s model)')
    if given:
        raise AgentsError('invalid-config', f"An antigravity role cannot use {', '.join(given)}: agy acp "
                                            'has no way to apply it.')
    return settings


def child_driver(preset: Any, cwd: Path) -> Any:
    """Build graftling's antigravity driver for ``preset`` working in ``cwd``.

    graftling checks the settings and finds ``agy`` (``invalid-config``,
    ``runtime-unavailable``); nothing is started.
    """
    from graftling.antigravity import antigravity_child_driver

    return antigravity_child_driver(host_settings(preset), cwd)


def prepare_child(preset: Any, caller: Any, cwd: Path) -> dict:
    """Return the frozen launch request for one Task-free antigravity child of ``preset``.

    The role's ``model`` and ``reasoning_effort`` go to graftling as the
    create's selection, so graftling switches to exactly that model and
    refuses an effort that contradicts the model id.
    """
    selection = {'model': preset.model, 'reasoning_effort': preset.reasoning_effort}
    return child_driver(preset, cwd).prepare('antigravity', caller, selection=selection)
