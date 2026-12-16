"""User-owned Runtime connections; credentials remain in their native Runtime."""

from __future__ import annotations

import copy
import hashlib
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

import yaml

from graphtraj import file_lock
from graphtraj.execution.runner_io import write_yaml_durably
from graphtraj.execution.runner_models import RunnerError


NAME = re.compile(r"^[A-Za-z0-9_-]+$")
ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
EFFORTS = {
    'claude': ('low', 'medium', 'high', 'xhigh', 'max'),
    'codex': ('none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra'),
    'pi': ('off', 'minimal', 'low', 'medium', 'high', 'xhigh'),
    'dsh': ('off', 'low', 'high', 'max'),
    # agy's thought_level values (graftling sets the one a child asks for).
    'antigravity': ('low', 'medium', 'high', 'xhigh'),
}
# agy keeps its own login, home and endpoint, which graftling never reads or replaces.
ANTIGRAVITY_REFUSED = ('base_url', 'api_key_env', 'api')


def connections_file() -> Path:
    """Return the user-level catalog, independent of the current project."""
    return Path.home() / '.graphtraj' / 'connections.yml'


def _text(path: Path) -> str:
    """Read a regular catalog or represent an absent catalog without creating it."""
    if path.is_symlink():
        raise ValueError('Connections must be a regular file.')
    try:
        return path.read_text(encoding='utf-8')
    except FileNotFoundError:
        return ''


def validate_catalog(document: object) -> dict:
    """Validate only supported nonsecret fields, without echoing invalid values."""
    if not isinstance(document, dict) or set(document) != {'version', 'runtimes'}:
        raise ValueError('Connections require version and runtimes.')
    if type(document['version']) is not int or document['version'] != 1:
        raise ValueError('Unsupported connections version.')

    def entries(value: object) -> dict:
        """Require named mappings with unambiguous reference components."""
        if not isinstance(value, dict) or any(
            not isinstance(key, str) or not NAME.fullmatch(key)
            or not isinstance(item, dict) for key, item in value.items()
        ):
            raise ValueError('Connection entries require names and mappings.')
        return value

    def fields(value: dict, allowed: set[str], required: set[str]) -> None:
        """Reject arbitrary credential containers and unknown parameters."""
        if set(value) - allowed or required - set(value):
            raise ValueError('Unsupported or missing connection fields.')

    for runtime in entries(document['runtimes']).values():
        fields(runtime, {'runtime', 'home', 'providers'}, {'runtime', 'providers'})
        kind = runtime['runtime']
        if not isinstance(kind, str) or kind not in EFFORTS:
            raise ValueError('Choose codex, pi, dsh, claude or antigravity.')
        if kind == 'antigravity' and 'home' in runtime:
            raise ValueError('An antigravity entry takes no home: agy keeps its own.')
        if 'home' in runtime and (
            not isinstance(runtime['home'], str) or not Path(runtime['home']).is_absolute()
            or '\x00' in runtime['home']
        ):
            raise ValueError('Runtime home must be an absolute directory path.')
        for provider_id, provider in entries(runtime['providers']).items():
            fields(provider, {'base_url', 'api_key_env', 'pass_env', 'api', 'models'}, {'models'})
            if kind == 'antigravity' and set(provider) & set(ANTIGRAVITY_REFUSED):
                raise ValueError('An antigravity provider takes no base_url, api_key_env or api: '
                                 'agy runs with its own login and endpoint.')
            endpoint = provider.get('base_url')
            if endpoint is not None:
                if not isinstance(endpoint, str):
                    raise ValueError('Base URL must be HTTP(S) without credentials.')
                parsed = urlsplit(endpoint)
                if (parsed.scheme not in {'http', 'https'} or not parsed.hostname
                        or parsed.username or parsed.password or parsed.query or parsed.fragment):
                    raise ValueError('Base URL must be HTTP(S) without credentials, query or fragment.')
            # A DSH provider without base_url is DSH's own provider of that id; graftling
            # refuses one the installed DSH does not serve when it is discovered or launched.
            env = provider.get('api_key_env')
            if env is not None and (not isinstance(env, str) or not ENV_NAME.fullmatch(env)):
                raise ValueError('api_key_env must be an environment variable name.')
            passed = provider.get('pass_env', [])
            if not isinstance(passed, list) or any(
                not isinstance(name, str) or not ENV_NAME.fullmatch(name) for name in passed
            ):
                raise ValueError('pass_env must list environment variable names.')
            if kind == 'codex' and env and not endpoint and provider_id != 'openai':
                raise ValueError('A Codex native provider key override requires its explicit Base URL.')
            api = provider.get('api')
            if api is not None and (not isinstance(api, str) or kind != 'pi' or api not in {
                'openai-completions', 'openai-responses', 'anthropic-messages',
            }):
                raise ValueError('Unsupported provider API for this Runtime.')
            if kind == 'pi' and endpoint and api is None:
                raise ValueError('A custom Pi provider requires api.')
            for model in entries(provider['models']).values():
                fields(model, {'id', 'alias', 'source', 'supported_efforts'}, {'id', 'source'})
                for key in ('id', 'alias'):
                    if key in model and (not isinstance(model[key], str) or not model[key].strip()
                                         or any(ord(c) < 32 for c in model[key])):
                        raise ValueError('Model id and alias must be nonempty text.')
                if not isinstance(model['source'], str) or model['source'] not in {'manual', 'native'}:
                    raise ValueError('Model source must be manual or native.')
                efforts = model.get('supported_efforts')
                if efforts is not None and (not isinstance(efforts, list) or any(
                    not isinstance(item, str) or item not in EFFORTS[kind] for item in efforts
                ) or len(set(efforts)) != len(efforts)):
                    raise ValueError('Unsupported model reasoning efforts.')
    return copy.deepcopy(document)


def apply_changes(catalog: dict, changes: object) -> dict:
    """Set, replace or remove whole Runtime entries, then validate the result.

    An entry value replaces that entry completely; null removes an existing one.
    """
    if (not isinstance(changes, dict) or set(changes) != {'runtimes'}
            or not isinstance(changes['runtimes'], dict) or not changes['runtimes']):
        raise ValueError('Changes require a nonempty runtimes mapping.')
    document = copy.deepcopy(catalog)
    for name, entry in changes['runtimes'].items():
        if entry is not None:
            document['runtimes'][name] = copy.deepcopy(entry)
        elif name in document['runtimes']:
            del document['runtimes'][name]
        else:
            raise ValueError('Only a configured Runtime entry can be removed.')
    return validate_catalog(document)


def read_catalog() -> tuple[dict, str]:
    """Read safe settings and the exact byte revision used for conflict checks."""
    from graphtraj.configuration.project_roles import _UniqueKeyLoader

    text = _text(connections_file())
    try:
        document = yaml.load(text, Loader=_UniqueKeyLoader) if text else {'version': 1, 'runtimes': {}}
        return validate_catalog(document), hashlib.sha256(text.encode('utf-8')).hexdigest()
    except yaml.YAMLError:
        raise ValueError('Connections are not valid YAML.') from None


def resolve_connection(reference: str, effort: str | None) -> dict:
    """Resolve an exact Runtime/provider/model reference into existing role fields."""
    document, revision = read_catalog()
    try:
        runtime_id, provider_id, model_id = reference.split('/')
        runtime = document['runtimes'][runtime_id]
        provider = runtime['providers'][provider_id]
        model = provider['models'][model_id]
    except (ValueError, KeyError):
        raise ValueError('Unknown Runtime/provider/model connection reference.') from None
    supported = model.get('supported_efforts')
    if effort is not None and (effort not in EFFORTS[runtime['runtime']]
                              or supported is not None and effort not in supported):
        raise ValueError('The selected reasoning effort is not supported by this model.')
    homes = {'codex': ('CODEX_HOME', '.codex'), 'pi': ('PI_CODING_AGENT_DIR', '.pi/agent'),
             'dsh': ('DSH_HOME', '.dsh'), 'claude': ('CLAUDE_CONFIG_DIR', '.claude')}
    if runtime['runtime'] == 'antigravity':
        # agy has no home setting; it keeps its own.
        home = None
    else:
        variable, default = homes[runtime['runtime']]
        home = runtime.get('home') or os.environ.get(variable) or str(Path.home() / default)
        if runtime['runtime'] == 'claude' and not runtime.get('home') and not os.environ.get(variable):
            home = None
    return {
        'runtime': runtime['runtime'],
        'model': f"{provider_id}/{model['id']}" if runtime['runtime'] == 'pi' else model['id'],
        'runtime_home': None if home is None else str(Path(home).resolve()),
        'runtime_provider': provider_id,
        'base_url': provider.get('base_url'), 'api_key_env': provider.get('api_key_env'),
        'pass_env': tuple(provider.get('pass_env', ())),
        'provider_api': provider.get('api'), 'connection_revision': revision,
        'model_source': model['source'],
    }


def connection_context(cwd: Path) -> tuple[Path, Path]:
    """Use project caller bindings when present, or the user directory for a standalone GUI."""
    from graphtraj.workspace.runner_project import discover_project_root, discover_runner_directory

    try:
        root = discover_project_root(cwd)
        return root, discover_runner_directory(root)
    except RunnerError as error:
        if error.code != 'PROJECT_NOT_FOUND':
            raise
        root = Path.home()
        return root, root / '.graphtraj' / 'runner'


def manage_connections(arguments: dict, *, cwd: Path) -> dict:
    """Read, preview, discover or atomically save a natively reviewed catalog.

    Save requires the byte revision returned by read. Partial changes apply to
    the catalog at that revision, also when previewed. Review runs before the
    replacement lock; the reviewed bytes are compared again under that lock.
    Existing Sessions keep the resolved configuration captured at dispatch.
    """
    return _manage_connections(arguments, cwd=cwd, review=True)


def _prepare_connection_save(
    arguments: dict,
    *,
    cwd: Path,
    before: dict,
    revision: str,
    path: Path,
) -> tuple[dict | None, Path, Path]:
    """Validate a connection save without side effects; return ``(proposal, root, runner)`` or ``proposal = None``."""
    from graphtraj.execution.runner_status import caller_alias

    if 'changes' in arguments:
        if 'catalog' in arguments:
            raise RunnerError('invalid-input', 'Send either a complete catalog or changes, not both.')
        if arguments.get('expected_revision') != revision:
            raise RunnerError('configuration-conflict', 'Connections changed; reload before applying changes.')
        after = apply_changes(before, arguments['changes'])
    else:
        after = validate_catalog(arguments.get('catalog'))
    root, runner_directory = connection_context(cwd)
    if caller_alias(runner_directory) is not None:
        raise RunnerError('authority-denied', 'Only the owning host may save user connections.')
    if arguments.get('expected_revision') != revision:
        raise RunnerError('configuration-conflict', 'Connections changed; reload before saving.')
    if before == after:
        return None, root, runner_directory
    return {'scope': 'user', 'path': str(path), 'before': before, 'after': after}, root, runner_directory


def preview_connection_proposal(arguments: dict, *, cwd: Path) -> dict | None:
    """Return the exact reviewed connection-save proposal without side effects, or ``None`` when no review is needed."""
    if arguments.get('action', 'read') != 'save':
        return None
    before, revision = read_catalog()
    proposal, _, _   = _prepare_connection_save(arguments, cwd=cwd, before=before, revision=revision,
                                                path=connections_file())
    return proposal


def _manage_connections(arguments: dict, *, cwd: Path, review: bool) -> dict:
    """Share validation and atomic saving with the identity-checked desktop entry.

    The entry point selects review; request fields cannot disable authorization.
    """
    from graphtraj.execution.approved_recovery import review_proposal

    action = arguments.get('action', 'read')
    before, revision = read_catalog()
    path = connections_file()
    view = {'scope': 'user', 'path': str(path), 'revision': revision, 'catalog': before,
            'account_access': 'unknown',
            'capabilities': {'read': True, 'preview': True, 'save': True,
                             # Runtime request values, not a claim of model support.
                             'reasoning_efforts': {kind: list(values) for kind, values in EFFORTS.items()},
                             'model_discovery': {'codex': 'native', 'pi': 'native', 'dsh': 'native-host', 'claude': 'native',
                                                 'antigravity': 'native'},
                             'custom_api': {'codex': ['responses'],
                                            'pi': ['openai-completions', 'openai-responses', 'anthropic-messages'],
                                            'dsh': ['anthropic-messages'], 'claude': ['anthropic-messages'],
                                            'antigravity': []}}}
    if action == 'read':
        return view
    if action == 'discover':
        from graphtraj.runtimes.model_discovery import discover_models

        runtime  = before['runtimes'].get(arguments.get('runtime'))
        provider = arguments.get('provider')
        if runtime is None:
            raise ValueError('Choose a configured Runtime entry.')
        if provider is not None and not isinstance(provider, str):
            raise ValueError('provider must name one provider.')
        return {**view, 'discovery': {
            'runtime_entry': arguments['runtime'],
            **({'provider': provider} if provider is not None else {}),
            **discover_models(runtime, provider),
        }}
    if action == 'preview':
        if 'changes' in arguments:
            if 'catalog' in arguments:
                raise RunnerError('invalid-input', 'Send either a complete catalog or changes, not both.')
            if arguments.get('expected_revision') != revision:
                raise RunnerError('configuration-conflict', 'Connections changed; reload before applying changes.')
            after = apply_changes(before, arguments['changes'])
        else:
            after = validate_catalog(arguments.get('catalog'))
        return {**view, 'catalog': after, 'applied': False}
    if action != 'save':
        raise ValueError('Choose read, preview, save or discover.')
    proposal, root, runner_directory = _prepare_connection_save(
        arguments, cwd=cwd, before=before, revision=revision, path=path,
    )
    if proposal is None:
        return {**view, 'applied': False}
    after = proposal['after']
    if review:
        decision = review_proposal(proposal, root, runner_directory)
        if not isinstance(decision, dict) or decision.get('decision') != 'accept':
            raise RunnerError('connection-change-denied','The selected reviewer did not approve this configuration change; nothing was written.')
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_suffix(".lock")
    lock.touch(exist_ok=True)
    with file_lock.replacement_lock(lock):
        if read_catalog()[1] != revision:
            raise RunnerError('configuration-conflict', 'Connections changed before saving; nothing was written.')
        write_yaml_durably(path, after)
    saved, revision = read_catalog()
    return {**view, 'catalog': saved, 'revision': revision, 'applied': True}
