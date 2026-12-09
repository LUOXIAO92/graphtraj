"""Run Linux desktop adoption with public registration and controlled model work.

Run only on an unbound disposable CI host. Current caller identity is never
removed or replaced. All setup, Task and Session state uses public operations.
"""

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
from typing import Any, Callable

from graphtraj.interfaces.local_tool import bind


def operate(call: Callable[[dict], Any], feature: str, arguments: dict) -> dict:
    """Require a successful response from the bound public tool."""
    reply = call({'action': 'execute', 'feature': feature, 'arguments': arguments})
    assert not reply.failed, reply.document
    return reply.document


def observe_member(project: Path, task_id: str, alias: str) -> dict:
    """Read one member's public session state as the human desktop observer.

    Runs the installed ``graphtraj-tool --desktop-observer`` exactly as the desktop
    app does; no caller identity is created, removed or replaced.
    """
    tool = os.environ.get('GRAPHTRAJ_TOOL') or str(Path(sys.executable).with_name('graphtraj-tool'))
    completed = subprocess.run([tool,'--desktop-observer', '--allowed-features', 'desktop_activity'],
                               cwd=project, capture_output=True, text=True, timeout=60, check=True,
                               input=json.dumps({'action': 'execute', 'feature': 'desktop_activity',
                                                 'arguments': {'task_id': task_id}}) + '\n')
    reply = json.loads(completed.stdout)
    assert not reply.get('failed'), reply
    member = next(agent for agent in reply['result']['agents'] if agent['alias'] == alias)
    return {'session': member.get('session'), 'state': member.get('state'),
            'last_outcome': member.get('last_outcome')}


def main() -> None:
    """Retain one public host binding until the controlled execution completes."""
    assert sys.platform == 'linux', 'This fixture is for the target Linux CI host'
    root = Path(os.environ['ADOPTION_ROOT']).resolve()
    evidence = root / 'evidence'
    evidence.mkdir(parents=True, exist_ok=True)
    result = {'passed': False, 'controlledData': True, 'modelExecution': False, 'events': []}
    try:
        project = root / 'activity-project'
        source = project / 'source'
        source.mkdir(parents=True)
        for args in (['init', '--initial-branch=main'], ['config', 'user.name', 'Linux Adoption'],
                     ['config', 'user.email', 'adoption@example.invalid']):
            subprocess.run(['git', *args], cwd=source, check=True, capture_output=True)
        (source / 'fixture.txt').write_text('Controlled Linux desktop input; no real model execution.\n')
        subprocess.run(['git', 'add', 'fixture.txt'], cwd=source, check=True)
        subprocess.run(['git', 'commit', '-m', 'Controlled adoption source'], cwd=source, check=True)
        fixture_bin = root / 'fixture-bin'
        fixture_bin.mkdir()
        runtime = Path(__file__).with_name('linux_adoption_runtime.py').resolve()
        executable = fixture_bin / 'codex'
        executable.write_text(f'#!{sys.executable}\nimport runpy\nrunpy.run_path({str(runtime)!r}, run_name="__main__")\n')
        executable.chmod(0o755)
        os.environ['PATH'] = str(fixture_bin) + os.pathsep + os.environ['PATH']
        # Public Task operations resolve configuration from the host's cwd.
        os.chdir(project)
        call = bind(project)
        operate(call, 'project_setup', {'source_repository': str(source), 'apply': True, 'create_dev': True})
        (project / '.graphtraj/roles.yml').write_text(
            'roles:\n  observer:\n    runtime: codex\n    model: gpt-5.3-codex\nrole_tree:\n  observer: {}\n')
        registered = operate(call, 'task_register', {'task_id': '1', 'task_name': 'controlled-linux',
            'title': 'Controlled Linux desktop observation', 'source': 'https://github.com/example/desktop-test/issues/1', 'schema_version': 2, 'parent_id': None, 'disposition': 'active', 'replaced_by': [], 'retirement_reason': None,
            'body': 'Controlled message/tool/usage records, not real model execution.', 'dependencies': [],
            'dependency_artifacts': {}})
        result['registration'] = registered
        graph = operate(call, 'task_graph', {})
        assert len(graph['tasks']) == 1, graph
        task_id = graph['tasks'][0]['task_id']
        (project / 'controlled-input.txt').write_text('Disposable CI fixture authorized to emit known records.\n')
        operate(call, 'task_update', {'task_id': task_id, 'status': 'ready',
            'active_team_ordinal': None, 'worktree': None, 'branch': None, 'current_candidate': None,
            'caused_by_event_ids': [], 'evidence_refs': ['controlled-input.txt']})
        terminal = threading.Event()

        def receive(event: dict) -> None:
            """Receive completion on this same public host connection."""
            result['events'].append(event)
            terminal.set()

        with tempfile.TemporaryDirectory(prefix='graphtraj-linux-control-') as control:
            with socket.socket(socket.AF_UNIX) as listener:
                listener.bind(str(Path(control) / 'fixture.sock'))
                listener.listen(1)
                listener.settimeout(30)
                os.environ['LINUX_ADOPTION_CONTROL'] = str(Path(control) / 'fixture.sock')
                with bind(project, event_receiver=receive) as host:
                    launched = operate(host, 'swarm', {'tasks': [{'task_id': task_id,
                        'role': 'observer', 'instruction': 'Emit the controlled desktop records and await test release.'}]})
                    task = launched['tasks'][0]
                    assert task['launch_status'] == 'launched', launched
                    result['task'] = task
                    try:
                        with listener.accept()[0] as connection:
                            connection.settimeout(30)
                            assert connection.recv(128) == b'controlled records ready\n'
                            environment = {**os.environ, 'ADOPTION_ACTIVITY_PROJECT': str(project),
                                'ADOPTION_AGENT_ALIAS': task['alias'], 'ADOPTION_TASK_ID': task_id}
                            try:
                                desktop = Path(__file__).resolve().parents[1] / 'desktop'
                                completed = subprocess.run(['node', 'tests/adoption-linux.mjs'], cwd=desktop,
                                                           env=environment, timeout=240)
                                result['uiExitCode'] = completed.returncode
                                result['ui'] = json.loads((evidence / 'ui-result.json').read_text())
                            finally:
                                connection.sendall(b'finish')
                        assert terminal.wait(30), 'Runner did not deliver completion to the retained host'
                        assert result['events'][-1]['event'] == 'completed', result['events']
                        # `subagents status` needs a verified caller (agents.py run_agents_feature) and
                        # this host is an unbound CI process by design. Read what it already holds:
                        # the retained completion event, and the human desktop observer's public read.
                        completion = result['events'][-1]
                        ended = json.loads(completion['message'].split('\n', 1)[1])
                        result['afterCompletion'] = observe_member(project, task_id, task['alias'])
                        final = {**result['afterCompletion'], 'execution_id': completion['execution'],
                                 'outcome': ended['outcome']}
                        assert completion['alias'] == task['alias'], completion
                        assert final['state'] == 'idle' and final['last_outcome'] == 'completed', final
                        assert ended['outcome'] == 'completed' and ended['execution_id'] == completion['execution'], ended
                        assert result['uiExitCode'] == 0 and result['ui']['uiPassed'], result['ui']
                        # The same Session ran throughout the GUI checks and is the one that completed.
                        assert {'session': ended['session'], 'execution_id': completion['execution']} == {
                            'session': task['session'], 'execution_id': task['execution_id']}, (ended, task)
                        assert final['session'] == result['ui']['controlledExecution']['session'] == task['session']
                        assert result['ui']['controlledExecution']['state'] == 'running', result['ui']
                        result['passed'] = True
                    except Exception as error:
                        result['failure'] = str(error)
                        (evidence / 'result.json').write_text(json.dumps(result, indent=2))
                        raise
                    finally:
                        if not terminal.is_set():
                            # Record the attempt without masking the failure above: an unbound
                            # host may be refused subagents control (authority-unavailable).
                            reply = host({'action': 'execute', 'feature': 'subagents',
                                          'arguments': {'action': 'interrupt', 'agent': task['alias']}})
                            result['cleanup'] = reply.document
    except Exception as error:
        result['failure'] = str(error)
        raise
    finally:
        (evidence / 'result.json').write_text(json.dumps(result, indent=2))
        print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
