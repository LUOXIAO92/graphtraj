"""Human desktop observation of actual members and their existing native Traces."""
from __future__ import annotations

from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path

import yaml

from graphtraj.configuration.project_configuration import load_project_configuration, ProjectConfiguration
from graphtraj.execution.runner_models import RunnerError
from graphtraj.execution.runner_connection import current_parent_connection
from graphtraj.execution.runner_status import (
    project_redact, read_alias_mapping, require_project_reader, runtime_caller_is_bound, _status_session,
)
from graphtraj.runtimes.runtime_adapter import current_host_connection
from graphtraj.graph.delivery_state import read_team
from graphtraj.graph.task_graph import _load_states
from graphtraj.runtimes.activity import TraceReader, redact
from graphtraj.workspace.runner_project import discover_runner_directory, discover_project_root


human_observer: ContextVar[bool] = ContextVar("human_observer", default=False)


# Readers keep source bindings only; portable checkpoints carry authenticated offsets.
_READERS: dict[tuple[str, ...], TraceReader] = {}


def observe(
    cwd: Path,
    task_id: str | None = None,
    alias: str | None = None,
    cursor: str | None = None,
) -> dict:
    """Return project activity to the human desktop or a verified project caller.

    A request can select only a recorded Task/member, never a filesystem path
    or caller identity. Existing OS/native identity checks precede any Trace
    read. Agents read the project's development records across Agents and
    models with credentials and control material redacted; no messaging or
    control is provided, and an unknown native source never becomes human.
    """
    runner = discover_runner_directory(cwd)
    from graphtraj.interfaces.desktop_host import owns_project

    window = human_observer.get() and owns_project(cwd)
    if window:
        return _observe(cwd, runner, task_id, alias, cursor)
    caller = require_project_reader(runner)
    # The desktop flag with no native context at all is the user's own host.
    human = (human_observer.get() and caller is None and not runtime_caller_is_bound()
             and current_parent_connection() is None and current_host_connection() is None)
    if task_id is None and alias is None and not human:
        # Defaults stay on the real hierarchy; only an explicit read lists project sources.
        raise ValueError('Supply task_id or alias for an explicit project read; '
                         'the current hierarchy view is subagents status.')
    return project_redact({**_observe(cwd, runner, task_id, alias, cursor), 'scope': 'project'})


def _observe(cwd: Path, runner: Path, task_id: str | None, alias: str | None, cursor: str | None) -> dict:
    """Read the selected project source for an already authorized observer."""
    configuration = load_project_configuration(cwd)
    if task_id is None:
        return project_activity(cwd, runner, configuration, alias, cursor)
    states = _load_states(configuration.state / 'tasks')
    if task_id not in states:
        raise ValueError('Choose a registered Task.')
    aliases, current = _task_aliases(*states[task_id], runner, registration_order(configuration.state))
    agents = []
    mappings = {}
    for member in sorted(aliases):
        try:
            mapping, session_directory = read_alias_mapping(runner, member)
            if mapping['task_id'] != task_id:
                continue
            mappings[member] = mapping
            retired = not (session_directory / 'mapping.yml').is_file()
            historical = member not in current or retired
            model = None
            try:
                launch = yaml.safe_load((session_directory / 'launch.yml').read_text())
                model = launch.get('context_evidence', {}).get('model')
            except (OSError, ValueError, AttributeError, yaml.YAMLError):
                pass
            state = {'activity': 'retired'} if retired else _status_session(
                mapping, session_directory, member, respond_to_abnormal=False,
            )
            agents.append({'alias': member, 'parent': mapping['parent'], 'runtime': mapping['runtime'],
                           'model': model, 'session': mapping['session'], 'historical': historical,
                           'state': state.get('activity'), 'last_outcome': state.get('last_outcome'),
                           'team': mapping['team_generation'],
                           'source': str(Path(mapping['trace_file']).resolve())})
        except (RunnerError, OSError, ValueError):
            agents.append({'alias': member, 'historical': member not in current,
                           'state': 'unavailable', 'reason': 'Member evidence is missing or inaccessible.'})
    response = {'task_id': task_id, 'agents': redact(agents), 'scope': 'human',
                'updated_at': datetime.now(timezone.utc).isoformat()}
    if alias is None:
        return response
    if alias not in aliases:
        raise ValueError('Choose an actual member of this Task.')
    if alias not in mappings:
        return {**response, 'events': [], 'availability': 'unavailable', 'cursor': cursor}
    mapping = mappings[alias]
    return {**response, **read_page(configuration.harness_root, mapping, alias, task_id, cursor)}


def registration_order(state_directory: Path) -> tuple[dict[str, int], set[str]]:
    """Return each member's position in the Worldline Team registrations and the Team starters.

    A start or member registration event names the registered Session by its
    ``mapping.yml`` evidence. The Session a ``team-started`` event registers
    holds the Team's lead seat, the one Main fills again on a handover.
    """
    from graphtraj.graph.delivery_worldline import read_worldline

    order: dict[str, int] = {}
    starters: set[str] = set()
    try:
        events = read_worldline(state_directory)
    except (OSError, ValueError):
        # Without readable registrations every live seat stays visible.
        events = []
    for index, event in enumerate(events):
        if event.get('event') in {'team-started', 'team-member-started', 'team-member-replaced'}:
            for ref in event.get('evidence_refs', ()):
                parts = Path(ref).parts
                if len(parts) >= 3 and parts[-1] == 'mapping.yml' and parts[-3] == 'sessions':
                    order[parts[-2]] = index
                    if event['event'] == 'team-started':
                        starters.add(parts[-2])
    return order, starters


def _task_aliases(
    directory: Path, task: dict, runner: Path, registrations: tuple[dict[str, int], set[str]],
) -> tuple[set[str], set[str]]:
    """Return every recorded member alias of one Task and its current seat holders.

    Seats name members; retained Trace records add members that left a seat.
    A current holder occupies a seat of the active Team with a live Session.
    The Team's lead seat has one holder: the top-level Session of the Team
    starter's role registered last, so an earlier one that Main handed over
    is history. Other top-level roles may hold seats in parallel. A member
    under a superseded or retired parent is history with it. History is not
    retirement: it stays readable by explicit alias.
    """
    order, starters = registrations
    aliases = set()
    seated: dict[str, int] = {}
    for team_path in (directory / 'teams').glob('*/team.yml'):
        team = read_team(team_path)
        members = [member['session_ref'] for member in team['members'].values() if member['session_ref']]
        aliases.update(members)
        if team['team_ordinal'] == task['active_team_ordinal'] and team['status'] == 'active':
            seated = {alias: position for position, alias in enumerate(members)}
    aliases.update(path.name for path in (directory / 'teams').glob('*/traces/*')
                   if (path / 'runner/session.yml').is_file())

    mappings = {}
    for alias in set(seated) | (starters & aliases):
        try:
            mappings[alias] = read_alias_mapping(runner, alias)
        except RunnerError:
            continue
    lead_roles = {mapping['role'] for alias, (mapping, _) in mappings.items() if alias in starters}
    parents: dict[str, str | None] = {}
    leads: dict[str, str] = {}
    for alias in seated:
        if alias not in mappings or not (mappings[alias][1] / 'mapping.yml').is_file():
            continue
        mapping = mappings[alias][0]
        parents[alias] = mapping.get('parent')
        if parents[alias] is not None and parents[alias] not in seated:
            # A parent outside this Team, as for a child Task's member, makes it
            # a top-level member here; a retired parent in this Team does not.
            try:
                outer = read_alias_mapping(runner, parents[alias])[0]
            except RunnerError:
                outer = {}
            if (outer.get('task_id'), outer.get('team_generation')) != (
                    mapping.get('task_id'), mapping.get('team_generation')):
                parents[alias] = None
        if parents[alias] is None and mapping['role'] in lead_roles:
            holder = leads.get(mapping['role'])
            rank = lambda member: (order.get(member, -1), seated[member])  # noqa: E731
            if holder is None or rank(alias) > rank(holder):
                leads[mapping['role']] = alias

    def current(alias: str) -> bool:
        """Return whether ``alias`` descends through live seats from a current top-level holder."""
        seen = set()
        while alias in parents and alias not in seen:
            seen.add(alias)
            if parents[alias] is None:
                role = mappings[alias][0]['role']
                return role not in leads or leads[role] == alias
            alias = parents[alias]
        return False

    return aliases, {alias for alias in parents if current(alias)}


def task_members(cwd: Path, summary_task_id: str | None = None) -> dict:
    """List the member Agents of current summary Tasks; see ``_task_members``."""
    from graphtraj.execution.runner_status import one_retained_scan

    with one_retained_scan():
        return _task_members(cwd, summary_task_id)


def _task_members(cwd: Path, summary_task_id: str | None = None) -> dict:
    """List the member Agents of current summary Tasks or of one chosen summary.

    By default the scope is every unfinished summary Task (an active Task with
    children, or a top-level one, that is not integrated) and its recursive
    child Tasks; retired and superseded members are omitted. ``summary_task_id`` selects one
    Task and its recursive children regardless of completion and also lists
    retired members as history. Reading changes no identity or state.

    Returns
    -------
    ``scope`` names the selected summary Task IDs. Each ``members`` entry has
    ``alias``, ``task_id``, ``team``, ``role``, ``runtime``, the actual Agent
    ``parent``, ``state`` (``active`` or ``standby``; ``None`` once retired),
    ``last_outcome``, ``historical`` and ``retired``. An activity other than
    running or idle is kept as the ``diagnostic`` of that two-state view.
    """
    from graphtraj.graph.task_graph import _load_state
    from graphtraj.graph.task_index import read_index, task_directory

    configuration = load_project_configuration(cwd)
    runner        = discover_runner_directory(cwd)
    index         = read_index(configuration.state)
    records       = index['tasks']
    children: dict[str, list[str]] = {key: [] for key in records}
    for key, record in records.items():
        if record['parent_id'] is not None:
            children[record['parent_id']].append(key)

    if summary_task_id is None:
        roots = [key for key, record in records.items()
                 if record['active'] and record['status'] != 'integrated'
                 and (children[key] or record['parent_id'] is None)]
    elif summary_task_id in records:
        roots = [summary_task_id]
    else:
        raise ValueError('Choose a registered Task.')

    # Recursive child Tasks share their summary's member view.
    scope   = set()
    pending = list(roots)
    while pending:
        key = pending.pop()
        if key not in scope:
            scope.add(key)
            pending.extend(children[key])

    # Only the Tasks in scope are read; the index already names their directories.
    states  = {key: (directory, _load_state(directory / 'task.yml')[1])
               for key in scope for directory in (task_directory(configuration.state, index, key),)}
    order   = registration_order(configuration.state) if scope else {}
    members = []
    for task_id in sorted(scope, key=int):
        aliases, current = _task_aliases(*states[task_id], runner, order)
        for member in sorted(aliases):
            try:
                mapping, session_directory = read_alias_mapping(runner, member)
            except RunnerError:
                continue
            if mapping['task_id'] != task_id:
                continue
            retired = not (session_directory / 'mapping.yml').is_file()
            if (retired or member not in current) and summary_task_id is None:
                continue
            entry = {'alias': member, 'task_id': task_id, 'team': mapping['team_generation'],
                     'role': mapping['role'], 'runtime': mapping['runtime'],
                     'parent': mapping['parent'], 'state': None, 'last_outcome': None,
                     'historical': retired or member not in current, 'retired': retired}
            if not retired:
                status = _status_session(mapping, session_directory, member, respond_to_abnormal=False)
                activity = status.get('activity')
                # An owner holding its execution without answering is still active.
                entry['state'] = 'active' if activity in {'running', 'unreachable'} else 'standby'
                entry['last_outcome'] = status.get('last_outcome')
                if activity not in {'running', 'idle'}:
                    entry['diagnostic'] = activity
            members.append(entry)
    return {'scope': sorted(roots, key=int), 'explicit': summary_task_id is not None,
            'members': members}


# The project inventory is shared by bounded pages, not rediscovered per Agent.
_PROJECT_MEMBERS: dict[str, dict[str, str | None]] = {}


def project_activity(
    cwd: Path,
    runner: Path,
    configuration: ProjectConfiguration,
    alias: str | None,
    cursor: str | None,
) -> dict:
    """List associated Main and members or read one selected source for a human.

    Only project-owned bindings are enumerated. No Runtime Home discovery or
    credential access is involved. Missing historical associations stay unknown.
    """
    root = configuration.harness_root
    key = str(root)
    response = {'task_id': None, 'agents': [], 'scope': 'human',
                'updated_at': datetime.now(timezone.utc).isoformat(),
                'notices': ['Main history without a verified source and recorded project is not covered.']}
    mains = {}
    for path in (runner / 'main-sessions').glob('*/session.yml'):
        try:
            binding = yaml.safe_load(path.read_text(encoding='utf-8'))
            if binding.get('cwd') != str(root):
                continue
            name = f"Main:{binding['runtime']}:{binding['session']}"
            mains[name] = binding
        except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError):
            response['notices'].append('Some Main associations are unreadable.')
    if alias is None:
        members = {}
        tasks = configuration.state / 'tasks'
        for task in _load_states(tasks) if tasks.exists() else {}:
            page = observe(cwd, task)
            for agent in page['agents']:
                members[agent['alias']] = task
                response['agents'].append({**agent, 'task_id': task, 'kind': 'member'})
        member_sessions = {(agent.get('runtime'), agent.get('session')) for agent in response['agents']}
        for name, binding in mains.items():
            if (binding['runtime'], binding['session']) in member_sessions:
                continue
            members[name] = None
            response['agents'].append({
                'alias': name, 'kind': 'main', 'task_id': None,
                'runtime': binding['runtime'], 'session': binding['session'],
                'historical': False, 'state': 'associated',
                'source': binding.get('activity', {}).get('trace_file'),
            })
        _PROJECT_MEMBERS[key] = members
        return redact(response)
    if key not in _PROJECT_MEMBERS:
        project_activity(cwd, runner, configuration, None, None)
    if alias not in _PROJECT_MEMBERS[key]:
        raise ValueError('Choose an associated Main or actual project member.')
    if alias in mains:
        binding = mains[alias]
        source = binding.get('activity', {}).get('trace_file')
        if not source:
            return {**response, 'events': [], 'availability': 'unavailable',
                    'reason': 'Main has no readable native source association; history is not covered.'}
        mapping = {**binding, 'trace_file': source}
        page = read_page(root, mapping, alias, None, cursor, main=True)
    else:
        mapping, _ = read_alias_mapping(runner, alias)
        task = _PROJECT_MEMBERS[key][alias]
        if mapping['task_id'] != task:
            raise ValueError('Project membership changed; refresh the Agent list.')
        page = read_page(root, mapping, alias, task, cursor)
    return {**response, **page}


def read_page(
    root: Path,
    mapping: dict,
    alias: str,
    task_id: str | None,
    cursor: str | None,
    *,
    main: bool = False,
) -> dict:
    """Normalize a recorded source before applying Main's per-record project scope."""
    source = Path(mapping['trace_file']).resolve()
    if mapping['runtime'] == 'antigravity':
        from graphtraj.runtimes.antigravity.activity import member_source

        # agy's records are only in the member's Session archive, never in its Trace file.
        source = member_source(root, mapping['session'])
    key = (str(root), mapping['runtime'], mapping['session'], str(source))
    if key not in _READERS:
        _READERS[key] = TraceReader(source, mapping['runtime'], mapping['session'])
    page = _READERS[key].page(cursor)
    projects = {}
    events = []
    excluded = 0
    for event in page['events']:
        if main:
            cwd = event.get('cwd')
            if (not isinstance(cwd, str)
                    or event.get('native_session') != mapping['session']
                    or event.get('source_kind') != 'main'):
                excluded += 1
                continue
            if cwd not in projects:
                try:
                    projects[cwd] = discover_project_root(Path(cwd)) if Path(cwd).is_absolute() else None
                except (OSError, ValueError, RunnerError):
                    projects[cwd] = None
            if projects[cwd] != root:
                excluded += 1
                continue
        event.update(task_id=task_id, agent=alias, session=mapping['session'])
        if 'usage' in event:
            usage = event['usage']
            usage.update(task_id=task_id, agent=alias, session=mapping['session'],
                         runtime=mapping['runtime'], model=event.get('model'), time=event.get('time'))
            identity = usage.get('call_id') or usage.get('observation_id')
            if identity:
                usage['identity'] = f"{mapping['runtime']}:{mapping['session']}:{identity}"
        events.append(event)
    page['events'] = events
    if excluded:
        page['notices'] = ['Native records belonging elsewhere or without a recorded project were excluded.']
    return page
