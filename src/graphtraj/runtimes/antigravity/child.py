"""Antigravity roles: a role's settings for graftling's ``agy acp`` driver.

graftling owns the driver, the ACP protocol and the validation of its
settings (``executable``, ``mode``, ``sandbox``, ``add_dirs``). GraphTraj only
maps a role onto them: ``executable`` selects the driver's agy, ``mode``,
``sandbox`` and ``add_dirs`` are this launch's settings, and the role's
``model`` and ``reasoning_effort`` are the selection. Runner members and
Task-free children use the same request.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from graftling import AgentsError, Caller

# Role fields that agy acp has no channel for, so a role setting them is refused
# rather than started without them.
UNAPPLIED_FIELDS = ('base_url', 'api_key_env', 'codex', 'pi', 'claude')
# The role settings graftling takes per launch; ``executable`` is the driver's.
LAUNCH_SETTINGS = ('mode', 'sandbox', 'add_dirs')


def host_settings(preset: Any) -> dict:
    """Return the role's ``antigravity`` mapping, refusing role fields agy cannot apply.

    Parameters
    ----------
    preset
        A resolved :class:`~graphtraj.configuration.project_roles.RolePreset`
        whose ``runtime`` is ``antigravity``.

    Raises
    ------
    AgentsError
        ``invalid-config`` for a key or endpoint, another Runtime's settings,
        a read-only Worktree (agy has no read-only mode) or a model in the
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
    """Build graftling's antigravity driver for ``preset`` working in ``cwd``; nothing starts.

    graftling checks the settings and finds ``agy`` (``invalid-config``,
    ``runtime-unavailable``).
    """
    from graftling.antigravity import antigravity_child_driver

    return antigravity_child_driver(host_settings(preset), cwd)


def launch_request(role: Any, cwd: Path, harness_root: Path) -> dict:
    """Return the frozen ``agy acp`` launch request for one execution of a resolved role.

    ``role`` is a :class:`~graphtraj.configuration.role_definitions.ResolvedChildRole`.
    graftling checks both setting parts (unknown keys and wrong values are
    ``invalid-config``), switches to exactly the role's model and refuses an
    effort that contradicts the model id. GraphTraj adds the project root and
    the role text, which leads a new Session's first prompt.
    """
    from graftling.antigravity import antigravity_child_driver

    preset    = role.settings
    settings  = host_settings(preset)
    launch    = {key: settings[key] for key in LAUNCH_SETTINGS if key in settings}
    driver    = antigravity_child_driver({key: value for key, value in settings.items()
                                          if key not in LAUNCH_SETTINGS}, cwd)
    selection = {'model': preset.model, 'reasoning_effort': preset.reasoning_effort}
    prepared  = driver.prepare('antigravity', Caller('graphtraj', None), selection=selection, settings=launch)
    request   = dict(prepared['adapter_request'])
    request.update(harness_root=str(harness_root),
                   instructions=''.join(part for part in (role.system_instructions, role.instructions) if part))
    if preset.pass_env:
        request['pass_env'] = list(preset.pass_env)
    return request
