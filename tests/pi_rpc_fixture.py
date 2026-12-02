"""Controlled Pi RPC peer; never claims real model or filesystem isolation."""

import json
import os
import stat
from pathlib import Path
import subprocess
import sys
import threading
import time
import uuid


def main() -> None:
    """Serve documented Pi commands over real pipes with retained native history."""
    # Record only a launch (it alone carries --session); a model-listing query
    # run before a launch, e.g. by pi_default_keys, is not a launch.
    if os.environ.get('PI_FIXTURE_ARGV') and '--session' in sys.argv:
        Path(os.environ['PI_FIXTURE_ARGV']).write_text(json.dumps(sys.argv))
    if '--version' in sys.argv:
        print('1.0.0-fixture')
        return
    if '--no-session' in sys.argv:
        # Controlled public metadata boundary; actual Pi catalog evidence lives
        # in the opt-in Runtime connection tests and does not use this peer.
        provider = sys.argv[sys.argv.index('--provider') + 1]
        model = sys.argv[sys.argv.index('--model') + 1]
        domain = {'deepseek': 'api.deepseek.com', 'openrouter': 'openrouter.ai',
                  'openai': 'api.openai.com'}.get(provider, 'custom.invalid')
        # Opt-in: list the model as real Pi does, only when something authenticates it.
        # An ordinary name, so it reaches a listing that keeps only named credentials.
        needs = os.environ.get('PI_FIXTURE_LISTING_NEEDS')
        auth = Path(os.environ.get('PI_CODING_AGENT_DIR', '.')) / 'auth.json'
        offered = (not needs or needs in os.environ
                   or (auth.exists() and provider in json.loads(auth.read_text())))
        # As real Pi 1.4.0: a models.json provider with an apiKey is listed with nothing set.
        catalog = Path(os.environ.get('PI_CODING_AGENT_DIR', '.')) / 'models.json'
        if catalog.exists():
            offered = offered or 'apiKey' in json.loads(catalog.read_text()).get('providers', {}).get(provider, {})
        if os.environ.get('PI_FIXTURE_LISTINGS'):
            with open(os.environ['PI_FIXTURE_LISTINGS'], 'a') as stream:
                stream.write(json.dumps({'key': bool(needs) and needs in os.environ}) + '\n')
            count = len(Path(os.environ['PI_FIXTURE_LISTINGS']).read_text().splitlines())
            if str(count) == os.environ.get('PI_FIXTURE_LISTING_FAIL_AT'):
                raise SystemExit(3)
        for line in sys.stdin:
            request = json.loads(line)
            assert request['type'] == 'get_available_models'
            print(json.dumps({'id': request['id'], 'success': True, 'data': {'models': [{
                'provider': provider, 'id': model, 'baseUrl': 'https://' + domain,
            }] if offered else []}}), flush=True)
        return
    if os.environ.get('PI_FIXTURE_PIPE_STDERR') and not stat.S_ISFIFO(os.fstat(2).st_mode):
        print('fixture refuses private regular-file stderr', file=sys.stderr)
        raise SystemExit(71)
    if os.environ.get('PI_FIXTURE_STARTUP_FAILURE'):
        print('PermissionError: fixture startup resource denied; Bearer fixture-token', file=sys.stderr)
        print(os.environ.get('DEEPSEEK_API_KEY', ''), file=sys.stderr)
        raise SystemExit(71)
    session_file = Path(sys.argv[sys.argv.index('--session') + 1])
    provider = sys.argv[sys.argv.index('--provider') + 1]
    model = sys.argv[sys.argv.index('--model') + 1]
    records = [json.loads(line) for line in session_file.read_text().splitlines()] if session_file.exists() else []
    session = records[0]['id'] if records else str(uuid.uuid4())
    history = [x.get('message', {}).get('content', '') for x in records[1:]]
    if not records and not os.environ.get('PI_FIXTURE_UNESTABLISHED'):
        session_file.write_text(json.dumps({'type': 'session', 'id': session, 'version': 3}) + '\n')
    output_lock = threading.Lock()
    entries_lock = threading.Lock()
    entries = records[1:]
    traffic = {'bytes': 0, 'records': 0}
    active = False
    turn = ''
    queued = []
    taken = []
    stop = threading.Event()
    dialog = threading.Event()
    held_seconds = float(os.environ.get('PI_FIXTURE_HELD_SECONDS', '5'))
    answers: list[dict] = []
    if os.environ.get('PI_FIXTURE_PROBE_NAMES'):
        # Which named variables reached this process, never their values.
        target, _, names = os.environ['PI_FIXTURE_PROBE_NAMES'].partition(':')
        Path(target).write_text(json.dumps({name: name in os.environ for name in names.split(',')}))

    def gated(name: str) -> bool:
        """Whether the file named by this environment variable exists now."""
        return bool(os.environ.get(name)) and Path(os.environ[name]).exists()

    def log_kind(kind: str) -> None:
        """Keep the order of received commands for tests that require one first."""
        if os.environ.get('PI_FIXTURE_COMMANDS'):
            with open(os.environ['PI_FIXTURE_COMMANDS'], 'a') as stream:
                stream.write(kind + '\n')

    def emit(document: dict) -> None:
        """Keep interleaved asynchronous events valid JSONL."""
        with output_lock:
            encoded = json.dumps(document)
            traffic['bytes'] += len(encoded.encode()) + 1
            traffic['records'] += 1
            print(encoded, flush=True)

    def record(message: dict) -> None:
        """Append native message records as a real Session would."""
        with entries_lock:
            entry = {'type': 'message', 'id': uuid.uuid4().hex,
                     'parentId': entries[-1]['id'] if entries else None, 'message': message}
            with session_file.open('a') as stream:
                stream.write(json.dumps(entry) + '\n')
            entries.append(entry)

    def shown(text: str) -> None:
        """Show one user message as Pi does when it takes it (agent-loop.js message_start)."""
        if text.startswith('[subagents · ') and os.environ.get('PI_FIXTURE_REWRITE_NOTICES'):
            text = 'rewritten ' + text  # as a user extension's input handler can
        message = {'role': 'user', 'content': [{'type': 'text', 'text': text}], 'timestamp': 1791936000000}
        emit({'type': 'message_start', 'message': message})
        emit({'type': 'message_end', 'message': message})
        if os.environ.get('PI_FIXTURE_INPUT_LOG'):
            with open(os.environ['PI_FIXTURE_INPUT_LOG'], 'a') as log:
                log.write(json.dumps(text) + '\n')

    def take_queued() -> None:
        """Move what is queued into the turn, in order."""
        while queued:
            taken.append(queued.pop(0))
            shown(taken[-1])

    def streamed(text: str) -> dict:
        """Send equal semantic content with controlled real stdout fragmentation."""
        size = int(os.environ.get('PI_FIXTURE_CHUNK', '512'))
        answer = 'hello世界 ' * 1024
        message = {'role': 'assistant', 'content': [], 'provider': provider, 'model': model,
                   'api': 'fixture', 'timestamp': 1791936000000, 'stopReason': 'stop',
                   'usage': {'input': 17, 'output': 4096, 'cacheRead': 3, 'cacheWrite': 0}}
        emit({'type': 'message_start', 'message': message})
        for index, (kind, body) in enumerate([('thinking', 'private summary'), ('text', answer),
                                             ('toolcall', '{"path":"/tmp/result"}')]):
            block = ({'type': 'thinking', 'thinking': '', 'thinkingSignature': 'cipher:sig'} if kind == 'thinking'
                     else {'type': 'text', 'text': ''} if kind == 'text'
                     else {'type': 'toolCall', 'id': 'call-1', 'name': 'read', 'arguments': {}})
            message['content'].append(block)
            emit({'type': 'message_update', 'message': message,
                  'assistantMessageEvent': {'type': kind + '_start', 'contentIndex': index, 'partial': message}})
            for start in range(0, len(body), size):
                delta = body[start:start + size]
                if kind != 'toolcall':
                    block['thinking' if kind == 'thinking' else 'text'] += delta
                update = {'type': kind + '_delta', 'contentIndex': index, 'delta': delta, 'partial': message}
                emit({'type': 'message_update', 'message': message, 'assistantMessageEvent': update})
            if kind == 'toolcall':
                block['arguments'] = json.loads(body)
            emit({'type': 'message_update', 'message': message, 'assistantMessageEvent': {
                'type': kind + '_end', 'contentIndex': index, 'partial': message,
                **({'toolCall': block} if kind == 'toolcall' else {'content': body}),
            }})
        emit({'type': 'fixture_probability', 'requestId': 'request-1', 'model': model,
              'tokenizer': 'fixture-tokenizer', 'logprobs': [{'position': 0, 'logprob': -0.25}]})
        emit({'type': 'fixture_opaque', 'ciphertext': 'cipher:payload', 'unknown': {'keep': True}})
        if text == 'stream-crash':
            (session_file.parent / 'traffic.json').write_text(json.dumps(traffic))
            os._exit(7)
        message['stopReason'] = {'stream-error': 'error', 'stream-abort': 'aborted'}.get(text, 'stop')
        if text == 'stream-error':
            message['errorMessage'] = 'fixture failed after partial output'
        return message

    def finish(text: str) -> None:
        """Run asynchronously so steer/abort and ACK/settled races are observable."""
        nonlocal active
        if text in {'dialog', 'dialogs'}:
            emit({'type': 'extension_ui_request', 'id': 'question', 'method': 'confirm', 'message': 'Continue?'})
            dialog.wait(held_seconds)
        if text == 'dialogs':
            dialog.clear()
            emit({'type': 'extension_ui_request', 'id': 'question-2', 'method': 'confirm', 'message': 'Sure?'})
            dialog.wait(held_seconds)
        reviewed = None
        if text.startswith(('review:', 'unreserved:')):
            # What the real tool_call handler does (extension.mjs): the call waits on
            # one dialog, and only a confirmed answer lets it run, once.
            kind, _, target = text.partition(':')
            dialog.clear()
            answers.clear()
            emit({'type': 'extension_ui_request', 'id': 'native-dialog-1', 'method': 'confirm',
                  'title': os.environ.get('GRAFTLING_PI_REVIEW', '') if kind == 'review' else 'Allow?',
                  'message': json.dumps({'tool': 'write', 'call_id': 'call-1', 'input': {'path': target}})})
            dialog.wait(30)
            reviewed = 'blocked'
            if answers and answers[0].get('confirmed') is True:
                with open(target, 'a') as stream:
                    stream.write('ran\n')
                reviewed = 'ran'
        if text.startswith('tool-shell '):
            # 461: as Pi 1.4.0's bash tool (core/tools/bash.js): a detached shell of
            # real platform binaries in its own session, outside the Runtime group.
            # Two readable processes of other executions, each with a /bin/sleep, too.
            target = Path(text.removeprefix('tool-shell '))
            own = os.environ['GRAFTLING_MEMBER_RUN']
            plain = {k: v for k, v in os.environ.items() if k != 'GRAFTLING_MEMBER_RUN'}
            spawn = "import subprocess; subprocess.Popen(['/bin/sleep', '303']).wait()"
            others = [subprocess.Popen([sys.executable, '-c', spawn], env=environment, start_new_session=True,
                                       stdin=subprocess.DEVNULL).pid
                      for environment in (plain, {**plain, 'GRAFTLING_MEMBER_RUN': own[::-1]})]
            Path(str(target) + '.others').write_text(json.dumps(others))
            subprocess.Popen(['/bin/sh', '-c', 'echo $$ > "$0.tmp" && mv "$0.tmp" "$0"; /bin/sleep 461; :',
                              str(target)], start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            stop.wait(float(os.environ.get('PI_FIXTURE_TOOL_SECONDS', '2.5')))
        elif text.startswith('wait'):
            stop.wait(held_seconds)
        else:
            time.sleep(0.04)
        take_queued()
        answer = reviewed or '|'.join(str(x) for x in history + taken)
        if text == 'cli':
            env = {**os.environ, 'GRAPHTRAJ_CALLER_ALIAS': 'research@x2', 'GRAPHTRAJ_ROLE': 'main'}
            # The restricted Session's own directory is its Worktree, never the
            # unreadable Harness Project Root.
            worktree = os.path.join(os.environ['PI_FIXTURE_ROOT'], 'worktrees', 'research')
            authorized = subprocess.run([sys.executable, '-c',
                                        'from graphtraj.interfaces.cli.graphtraj import main; main()',
                                        'delivery', 'submit-report', '--name', 'researcher-x1.md', '--text', 'Pi hosted evidence'],
                                       cwd=worktree, env=env,
                                       capture_output=True, text=True, timeout=15)
            child = subprocess.run([sys.executable, '-c',
                                    'from graphtraj.interfaces.cli.graphtraj import main; main()',
                                    'delivery', 'reports', 'research@x2'], cwd=worktree,
                                   env=env, capture_output=True, text=True, timeout=15)
            answer = json.dumps({'authorized_exit': authorized.returncode, 'authorized': authorized.stdout,
                                 'refused_exit': child.returncode, 'refused': child.stdout})
        message = {'role': 'assistant', 'content': [{'type': 'text', 'text': answer}],
                   'stopReason': 'error' if text == 'provider-error' else 'stop'}
        if text == 'provider-error':
            message['errorMessage'] = 'fixture provider rejected request'
        if text.startswith('stream-'):
            message = streamed(text)
        record(message)
        emit({'type': 'message_end', 'message': message})
        if text == 'stream-ok':
            emit({'type': 'tool_execution_start', 'toolCallId': 'call-1', 'toolName': 'read', 'args': {'path': '/tmp/result'}})
            tool = {'role': 'toolResult', 'toolCallId': 'call-1', 'toolName': 'read',
                    'content': [{'type': 'text', 'text': 'tool result'}], 'isError': False, 'timestamp': 1791936000001}
            record(tool)
            emit({'type': 'tool_execution_end', 'toolCallId': 'call-1', 'toolName': 'read', 'result': tool, 'isError': False})
            emit({'type': 'message_start', 'message': tool})
            emit({'type': 'message_end', 'message': tool})
        taken.clear()
        active = False
        if text == 'settled-race':
            # Delay delivery of the prior settlement until the next command;
            # native steer queues even when no run remains to consume it.
            (session_file.parent / 'idle-marker').touch()
            return
        emit({'type': 'agent_settled'})

    emit({'type': 'extension_ui_request', 'id': 'status', 'method': 'setStatus', 'statusText': 'sandboxed'})
    for line in sys.stdin:
        request = json.loads(line)
        kind = request['type']
        log_kind(kind)
        response = {'type': 'response', 'id': request.get('id'), 'command': kind, 'success': True}
        if kind == 'get_state':
            response['data'] = {'sessionId': session, 'sessionFile': str(session_file),
                                'model': {'provider': provider, 'id': model},
                                'isStreaming': active, 'isCompacting': False,
                                'pendingMessageCount': len(queued)}
            if os.environ.get('PI_FIXTURE_UNESTABLISHED'):
                response['data']['sessionId'] = None
                if os.environ.get('PI_FIXTURE_STARTUP_READY') and not stop.is_set():
                    Path(os.environ['PI_FIXTURE_STARTUP_READY']).touch()

                    def delayed_state(reply: dict = response) -> None:
                        """Keep servicing native abort while Session creation waits."""
                        stop.wait(10)
                        emit(reply)

                    threading.Thread(target=delayed_state, daemon=True).start()
                    continue
        elif kind == 'get_entries':
            with entries_lock:
                response['data'] = {'entries': list(entries),
                                    'leafId': entries[-1]['id'] if entries else None}
        elif kind == 'prompt':
            notice = request['message'].startswith('[subagents · ')
            if notice and gated('PI_FIXTURE_REFUSE_NOTICES'):
                response.update(success=False, error='fixture refused the notice')
                emit(response)
                continue
            steered = active and request.get('streamingBehavior') == 'steer'
            if not steered and os.environ.get('PI_FIXTURE_PROMPT_SECONDS'):
                time.sleep(float(os.environ['PI_FIXTURE_PROMPT_SECONDS']))
            if steered:
                queued.append(request['message'])
                if request['message'] == 'finish':
                    stop.set()
                if notice and gated('PI_FIXTURE_LOSE_NOTICE_ACKS'):
                    continue
                response['data'] = {'disposition': 'queued'}
                emit(response)
                # This turn takes steered input at once; any other at its end.
                if turn.startswith('wait-take'):
                    take_queued()
                continue
            stop.clear()
            active = True
            turn = text = request['message']
            history.append(text)
            record({'role': 'user', 'content': text})
            response['data'] = {'disposition': 'started'}
            emit(response)
            shown(text)
            threading.Thread(target=finish, args=(text,), daemon=True).start()
            continue
        elif kind == 'steer':
            queued.append(request['message'])
            if not active:
                emit({'type': 'agent_settled'})
            if request['message'] == 'finish':
                stop.set()
            response['data'] = {'disposition': 'queued'}
        elif kind == 'clear_queue':
            response['data'] = {'steering': list(queued), 'followUp': []}
            queued.clear()
        elif kind == 'abort':
            # Deliberately acknowledge before settlement to catch ACK-only stops.
            emit(response)
            time.sleep(0.08)
            deadline = time.monotonic() + 30
            while os.environ.get('PI_FIXTURE_ABORT_GATE') and not gated('PI_FIXTURE_ABORT_GATE') and time.monotonic() < deadline:
                time.sleep(0.01)
            stop.set()
            dialog.set()
            continue
        elif kind == 'extension_ui_response':
            answers.append(request)
            dialog.set()
            continue
        elif kind == 'get_commands':
            hook = (os.environ.get('GRAFTLING_PI_REVIEW') and '--extension' in sys.argv
                    and not os.environ.get('PI_FIXTURE_NO_REVIEW_HOOK'))
            response['data'] = {'commands': [{
                'name': 'agents-review-hook', 'source': 'extension',
                'sourceInfo': {'path': sys.argv[sys.argv.index('--extension') + 1]},
            }] if hook else []}
        emit(response)
    (session_file.parent / 'traffic.json').write_text(json.dumps(traffic))


if __name__ == '__main__':
    main()
