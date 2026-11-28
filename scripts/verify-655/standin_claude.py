"""REHEARSAL ONLY: a stand-in for the `claude` CLI. Nothing it prints is acceptance evidence.

It answers `--version`, a one-line `-p`, the checker fork (`--resume <id> --fork-session`: stream-json with a fresh
Session and a verdict from $STANDIN_VERDICT, default waiting), and a Main turn (`-p --input-format stream-json`, or
`standin-turn <project> <text>`, the rehearsal's stand-in for a USER line typed into the interactive Main) that
writes native-like transcript records under $STANDIN_PROJECTS and runs the project's configured Stop hooks with a
native-like Stop event, as Claude Code does. A second stream-json message that arrives while a hook runs is recorded
as a queue-operation enqueue.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import uuid

MODEL = 'claude-opus-5-5'
PROJECTS = Path(os.environ.get('STANDIN_PROJECTS', '/tmp/standin-projects'))


def append(path: Path, session: str, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a') as stream:
        stream.write(json.dumps({'sessionId': session, 'isSidechain': False, 'uuid': str(uuid.uuid4()),
                                 'timestamp': time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime()), **record}) + '\n')


def hooks(cwd: Path) -> list[str]:
    settings = cwd / '.claude' / 'settings.local.json'
    if not settings.exists():
        return []
    document = json.loads(settings.read_text())
    return [hook['command'] for entry in document.get('hooks', {}).get('Stop', []) for hook in entry['hooks']]


def turn(cwd: Path, session: str, text: str, answer: str, pending: list | None = None) -> None:
    transcript = PROJECTS / f'{session}.jsonl'
    prompt_id = str(uuid.uuid4())
    append(transcript, session, {'type': 'user', 'promptId': prompt_id, 'permissionMode': 'default',
                                 'message': {'role': 'user', 'content': text}})
    response = {'sessionId': session, 'isSidechain': False, 'uuid': str(uuid.uuid4()),
                'timestamp': time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime()), 'type': 'assistant',
                'effort': 'medium', 'requestedModel': MODEL, 'message': {
                    'id': 'msg_' + uuid.uuid4().hex, 'model': MODEL, 'role': 'assistant',
                    'content': [{'type': 'text', 'text': answer}]}}
    # Rehearsal knob: the response reaches the file after the Stop, first partly written (655 correction 2, Bx).
    late = (PROJECTS.parent / 'late-response').exists()
    if not late:
        with transcript.open('a') as stream:
            stream.write(json.dumps(response) + '\n')
    event = {'hook_event_name': 'Stop', 'session_id': session, 'transcript_path': str(transcript), 'cwd': str(cwd),
             'permission_mode': 'default', 'stop_hook_active': False, 'prompt_id': prompt_id,
             'last_assistant_message': answer, 'effort': 'medium'}
    for command in hooks(cwd):
        process = subprocess.Popen(command, shell=True, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)
        process.stdin.write(json.dumps(event))
        process.stdin.close()
        if late:
            line = json.dumps(response) + '\n'
            with transcript.open('a') as stream:
                time.sleep(0.5)
                stream.write(line[:30])
                stream.flush()
                time.sleep(0.5)
                stream.write(line[30:])
            late = False
        while process.poll() is None:
            if pending:
                pending.pop()
                append(transcript, session, {'type': 'queue-operation', 'operation': 'enqueue'})
            time.sleep(0.2)
        print(json.dumps({'type': 'system', 'subtype': 'hook_response', 'output': process.stdout.read()[:2000]}), flush=True)


def fork(argv: list[str]) -> int:
    child = str(uuid.uuid4())
    model = argv[argv.index('--model') + 1]
    sys.stdin.read()
    out = lambda event: print(json.dumps({**event, 'session_id': child}), flush=True)
    out({'type': 'system', 'subtype': 'init', 'model': model})
    verdict = json.dumps({'status': os.environ.get('STANDIN_VERDICT', 'waiting'), 'conclusion': 'Main may end this turn.',
                          'reason': 'Stand-in verdict (rehearsal).', 'nodes': ['1']})
    message = {'id': 'msg_' + uuid.uuid4().hex, 'model': model, 'role': 'assistant',
               'usage': {'input_tokens': 3, 'cache_creation_input_tokens': 0, 'cache_read_input_tokens': 900,
                         'output_tokens': 40}, 'content': [{'type': 'text', 'text': verdict}]}
    effort = argv[argv.index('--effort') + 1] if '--effort' in argv else None
    append(PROJECTS / f'{child}.jsonl', child, {'type': 'assistant', **({'effort': effort} if effort else {}),
                                                'message': message})
    out({'type': 'assistant', 'message': message})
    turn_hooks = hooks(Path.cwd())
    if turn_hooks and os.environ.get('PROBE655_FORK') is None:
        # As Claude Code does: the fork runs the project's Stop hooks for its own Session.
        event = {'hook_event_name': 'Stop', 'session_id': child, 'transcript_path': str(PROJECTS / f'{child}.jsonl'),
                 'cwd': str(Path.cwd()), 'permission_mode': 'default', 'stop_hook_active': False}
        for command in turn_hooks:
            subprocess.run(command, shell=True, input=json.dumps(event), capture_output=True, text=True)
    out({'type': 'result', 'subtype': 'success', 'is_error': False, 'result': verdict if 'FORK-OK' not in verdict
         else verdict, 'num_turns': 1})
    return 0


def main(argv: list[str]) -> int:
    if argv[:1] == ['--version']:
        print('2.1.314 (Claude Code) [rehearsal stand-in]')
        return 0
    if argv[:1] == ['--help']:
        lacks = (PROJECTS.parent / 'help-lacks-effort').exists()  # rehearsal knob: an older CLI without --effort
        print('Usage: claude [options] [command] [prompt]  [rehearsal stand-in]\n\nOptions:')
        for line in ('  -p, --print                       Print response and exit',
                     '  --verbose                         Override verbose mode setting from config',
                     '  --output-format <format>          Output format (choices: "text", "json", "stream-json")',
                     '  -r, --resume [value]              Resume a conversation by session ID',
                     '  --fork-session                    When resuming, create a new session ID',
                     '  --model <model>                   Model for the current session',
                     *([] if lacks else ['  --effort <level>                  Effort level (choices: "low", "medium", "high", "xhigh", "max")']),
                     '  --permission-mode <mode>          Permission mode to use for the session (choices:',
                     '                                    "acceptEdits", "auto", "bypassPermissions", "manual",',
                     '                                    "dontAsk", "plan")'):
            print(line)
        return 0
    if argv[:1] == ['standin-turn']:
        cwd, text = Path(argv[1]), argv[2]
        state = cwd / '.standin-session'
        session = state.read_text() if state.exists() else str(uuid.uuid4())
        state.write_text(session)
        turn(cwd, session, text, 'stand-in answer')
        return 0
    if '--fork-session' in argv:
        if (PROJECTS.parent / 'fork-fails').exists():  # rehearsal knob: a CLI that refuses the fork
            print('error: unknown option --fork-session (rehearsal knob)', file=sys.stderr)
            return 2
        if os.environ.get('PROBE655_FORK'):
            child = str(uuid.uuid4())
            sys.stdin.read()
            mode = argv[argv.index('--permission-mode') + 1] if '--permission-mode' in argv else 'default'
            print(json.dumps({'type': 'system', 'subtype': 'init', 'model': argv[argv.index('--model') + 1],
                              'permissionMode': mode, 'session_id': child}))
            print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False, 'result': 'FORK-OK', 'session_id': child}))
            for command in hooks(Path.cwd()):
                subprocess.run(command, shell=True, input=json.dumps({'hook_event_name': 'Stop', 'session_id': child,
                               'transcript_path': '/dev/null', 'cwd': str(Path.cwd()), 'stop_hook_active': False}),
                               capture_output=True, text=True)
            return 0
        return fork(argv)
    if '--input-format' in argv:
        session = str(uuid.uuid4())
        print(json.dumps({'type': 'system', 'subtype': 'init', 'model': MODEL, 'permissionMode': 'default',
                          'session_id': session}), flush=True)
        pending: list = []
        lines: list[str] = []

        def read() -> None:
            for line in sys.stdin:
                lines.append(line)
                pending.append(1)

        threading.Thread(target=read, daemon=True).start()
        handled = 0
        deadline = time.time() + 600
        while time.time() < deadline:
            if handled < len(lines):
                text = json.loads(lines[handled])['message']['content']
                handled += 1
                if pending:
                    pending.pop()
                turn(Path.cwd(), session, text, 'MAIN-OK' if handled == 1 else 'SECOND-OK', pending)
                print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False, 'result': 'ok',
                                  'session_id': session}), flush=True)
                if handled >= 2:
                    return 0
            time.sleep(0.1)
        return 0
    if '-p' in argv or '--print' in argv:
        sys.stdin.read()
        print(json.dumps({'type': 'system', 'subtype': 'init', 'model': MODEL, 'apiKeySource': 'none',
                          'claude_code_version': '2.1.314 (stand-in)', 'session_id': str(uuid.uuid4())}))
        print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False,
                          'result': f'{MODEL}; signed in with a Claude account (stand-in)'}))
        return 0
    print('stand-in: unsupported arguments', argv, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
