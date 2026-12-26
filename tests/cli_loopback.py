"""Real Codex CLI, isolated configuration, fake Responses endpoint. No model calls."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.send_error(404)

    def do_POST(self):
        if self.path != '/v1/responses':
            return self.send_error(404)
        value = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.requests.append((value['model'], value['reasoning']['effort'], value.get('service_tier')))
        item = dict(id='msg_1', type='message', role='assistant', phase='final_answer',
                    status='completed', content=[{'type':'output_text', 'text':'fixture-ok'}])
        rsp = dict(id='resp_'+uuid.uuid4().hex, object='response', status='completed',
                   model=value['model'], output=[item], usage=dict(input_tokens=10, output_tokens=2, total_tokens=12))
        events = [dict(type='response.created', response={**rsp, 'output':[], 'status':'in_progress'}),
                  dict(type='response.output_item.added', output_index=0, item=item),
                  dict(type='response.output_item.done', output_index=0, item=item),
                  dict(type='response.completed', response=rsp)]
        body = ''.join('event: '+e['type']+'\ndata: '+json.dumps(e)+'\n\n' for e in events).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def check(server, base):
    project = base / 'project'
    project.mkdir()
    home = base / 'config'
    home.mkdir()
    env = {k:os.environ[k] for k in ('PATH','PATHEXT','SYSTEMROOT','WINDIR','COMSPEC','TEMP','TMP','TMPDIR',
                                     'CODEX_RELAY_BIN') if k in os.environ}
    env.update(HOME=str(base), USERPROFILE=str(base), CODEX_HOME=str(home), LANG='en_US.UTF-8',
               NO_PROXY='*', APPDATA=str(base), LOCALAPPDATA=str(base))
    config = f'''model = "gpt-6.3-astra"
model_provider = "fixture"
model_reasoning_effort = "low"
service_tier = "priority"
[features]
fast_mode = true
[model_providers.fixture]
name = "Fixture"
base_url = "http://127.0.0.1:{server.server_port}/v1"
wire_api = "responses"
request_max_retries = 0
stream_max_retries = 0
'''
    (home/'config.toml').write_text(config, encoding='utf-8')

    def run(script, *args, text=''):
        command = [sys.executable, '-I', '-X', 'utf8', str(script), *args]
        p = subprocess.run(command, cwd=project, env=env, input=text, encoding='utf-8',
                           errors='replace', capture_output=True, timeout=80)
        if p.returncode:
            raise RuntimeError(f'{args} {p.stdout[-350:]} {p.stderr[-800:]}')
        return p.stdout

    run(ROOT/'install.py', '--project', str(project))
    relay = project/'.agents/skills/codex-relay/scripts/relay.py'
    runs = [
        ('start', 'one', '用 GPT-6.3 Astra，推理强度高，关闭 Fast', ('gpt-6.3-astra','high',None)),
        ('fix', 'one', '改用 GPT-6.2 Sol，中等推理，开启 Fast', ('gpt-6.2-sol','medium','priority')),
        ('fix', 'one', '关闭 Fast', ('gpt-6.2-sol','medium',None)),
        ('fix', 'one', None, ('gpt-6.2-sol','medium',None)),
        ('start', 'two', 'GPT-6.3 Astra，推理强度高，打开 Fast', ('gpt-6.3-astra','high','priority')),
        ('start', 'three', '用 GPT-6.3 Astra，推理强度中等', ('gpt-6.3-astra','medium','priority')),
        ('fix', 'three', '改为高推理', ('gpt-6.3-astra','high','priority')),
    ]
    ids = {}
    for index, (action, task, phrase, expected) in enumerate(runs, 1):
        opts = ['--prefer', phrase] if phrase else []
        preview = run(relay, 'preview', *([task] if action == 'fix' else []), *opts)
        assert len(server.requests) == index - 1, 'Preview initiated a turn'
        print(index, preview.strip(), flush=True)
        run(relay, action, task, *opts, text=f'本地回环验证 {index}')
        record = json.loads(run(relay, 'show', task))
        assert record['thread'] == ids.setdefault(task, record['thread'])
        assert record['events'][-1]['report'] == 'fixture-ok'
        assert len(server.requests) == index and server.requests[-1] == expected, (index, server.requests)
        print('  Received', server.requests[-1], flush=True)
    assert len(set(ids.values())) == 3
    assert (home/'config.toml').read_text(encoding='utf-8') == config
    assert '已核实' in run(ROOT/'verify.py', '--project', str(project), '--task', 'one')


def cleanup(temp):
    # Windows may keep a handle to CODEX_HOME briefly after the CLI exits.
    deadline = time.monotonic() + 30
    while True:
        try:
            shutil.rmtree(temp)
            return
        except OSError as exc:
            if getattr(exc, 'winerror', None) not in (32, 145) or time.monotonic() >= deadline:
                raise
            time.sleep(0.5)


if __name__ == '__main__':
    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        server.requests = []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        temp = Path(tempfile.mkdtemp(dir=Path.cwd())).resolve()
        try:
            check(server, temp)
        finally:
            server.shutdown()
            cleanup(temp)
            assert not temp.exists(), 'Test directory not removed'
    print('PASS: real CLI requests, per-task state, Fast changes, verifier, unchanged defaults and cleanup.')
