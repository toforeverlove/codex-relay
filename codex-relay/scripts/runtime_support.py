"""Platform-specific paths and process helpers shared by the relay and verifier."""
from contextlib import contextmanager
import os
from pathlib import Path
import stat
import subprocess
import sys

MAC_CODEX = Path('/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex')


def configure_io():
    # PowerShell and redirected streams must exchange UTF-8 even on legacy code pages.
    if os.name == 'nt':
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            if stream is not None and hasattr(stream, 'reconfigure'):
                stream.reconfigure(encoding='utf-8')


def is_link(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _find(names, extra=()):
    # Ignore relative entries and the current folder. Never search a project for tools.
    dirs = [Path(p.strip('"')) for p in os.get_exec_path() if p] + list(extra)
    cwd = Path.cwd()
    for folder in dirs:
        if not folder.is_absolute() or folder == cwd:
            continue
        for name in names:
            item = folder / name
            if item.is_file() and os.access(item, os.X_OK):
                return item
    return None


def codex_command():
    """Return an argv prefix. No prompt or user-supplied text is passed as an argument."""
    setting = os.environ.get('CODEX_RELAY_BIN')
    if setting:
        exe = Path(setting).expanduser()
        if not exe.is_absolute() or not exe.is_file() or not os.access(exe, os.X_OK):
            raise RuntimeError('CODEX_RELAY_BIN 需要指向可执行文件的绝对路径。')
        if os.name == 'nt' and exe.suffix.lower() not in ('.exe', '.cmd'):
            raise RuntimeError('Windows 请指定 Codex 的 .exe 或 .cmd 文件。')
        return [str(exe)]
    if os.name == 'nt':
        extra = []
        if os.environ.get('LOCALAPPDATA'):
            extra.append(Path(os.environ['LOCALAPPDATA']) / 'Programs/OpenAI/Codex/bin')
        if os.environ.get('APPDATA'):
            extra.append(Path(os.environ['APPDATA']) / 'npm')
        exe = _find(('codex.exe', 'codex.cmd'), extra)
    elif sys.platform == 'darwin' and MAC_CODEX.is_file() and os.access(MAC_CODEX, os.X_OK):
        exe = MAC_CODEX
    else:
        exe = _find(('codex',), [Path.home()/'.local/bin', Path('/opt/homebrew/bin'), Path('/usr/local/bin')])
    if exe is None:
        raise RuntimeError('找不到 Codex CLI。请安装、完成登录并重新打开 Antigravity，或设置 CODEX_RELAY_BIN。')
    return [str(exe)]


def git(project, *args):
    exe = _find(('git.exe',)) if os.name == 'nt' else Path('/usr/bin/git')
    if not exe or not exe.is_file():
        raise RuntimeError('此项目有 Git 元数据，请安装 Git 并确认它在 PATH 中。')
    return subprocess.check_output([str(exe), '--no-optional-locks', '-C', str(project),
                                    '-c', 'core.quotePath=false', *args],
                                   encoding='utf-8', errors='replace').rstrip('\n')


def task_folder(project):
    project = Path(project).resolve()
    local = project / '.codex-relay-local'
    if is_link(local):
        raise RuntimeError('本地记录目录不能是符号链接或目录联接。')
    folder = local
    if (project / '.git').exists():
        if not os.path.samefile(git(project, 'rev-parse', '--show-toplevel'), project):
            raise RuntimeError('请从所选 Git 项目根目录运行。')
        # Preserve existing records after the folder becomes a Git repository.
        if not (local.is_dir() and (local / '.gitignore').is_file()):
            folder = Path(git(project, 'rev-parse', '--absolute-git-dir')) / 'codex-relay'
    if is_link(folder):
        raise RuntimeError('记录目录不能是符号链接或目录联接。')
    return folder


@contextmanager
def project_lock(folder):
    path = folder / '.lock'
    if is_link(path):
        raise RuntimeError('任务锁不能是符号链接。')
    with path.open('a+b') as handle:
        # Close releases the OS lock even if the child command raises an error.
        try:
            if os.name == 'nt':
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError('未能锁定项目。请检查是否有其他交接正在执行以及目录权限。') from exc
        yield


@contextmanager
def local_rpc(command):
    """Talk only to the local Codex CLI. Non-interactive sessions never grant approvals."""
    import json
    from queue import Empty, Queue
    from threading import Thread
    from time import monotonic
    proc = subprocess.Popen(command + ['app-server', '--stdio'], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            encoding='utf-8', errors='replace')
    messages = Queue()

    def read():
        try:
            with proc.stdout:
                for line in proc.stdout:
                    messages.put(line)
        finally:
            messages.put(None)

    reader = Thread(target=read, daemon=True)
    reader.start()

    def send(obj):
        proc.stdin.write(json.dumps(obj) + '\n')
        proc.stdin.flush()

    def incoming(timeout=None):
        try:
            raw = messages.get(timeout=timeout)
        except Empty:
            raise RuntimeError('本地 Codex 服务响应超时。') from None
        if raw is None:
            raise RuntimeError('本地 Codex 服务已退出，未收到完整结果。')
        message = json.loads(raw)
        if 'method' in message and 'id' in message:
            send({'id': message['id'], 'error': {'code': -32601, 'message': 'No interactive approval'}})
        return message

    pending = []
    def request(num, method, params):
        send({'id':num, 'method':method, 'params':params})
        end = monotonic() + 45
        while True:
            msg = incoming(max(0, end-monotonic()))
            if msg.get('id') == num and 'method' not in msg:
                if 'error' in msg:
                    raise RuntimeError(f"Codex {method} 失败，" + str(msg['error'].get('message',''))[:350])
                return msg['result']
            if msg.get('method') in ('turn/completed', 'item/completed'):
                pending.append(msg)

    def next_event():
        return pending.pop(0) if pending else incoming()

    try:
        request(1, 'initialize', {'clientInfo': {'name':'codex_relay', 'version':'1.2.0'}})
        send({'method':'initialized', 'params':{}})
        yield request, next_event
    finally:
        try:
            proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=5 if os.name == 'nt' else 2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        reader.join(timeout=1)


def base_model(command, thread_id=None):
    """Resolve capabilities for partial requests without starting a turn."""
    with local_rpc(command) as (rpc, _):
        if thread_id:
            th = rpc(2, 'thread/read', {'threadId':thread_id})['thread']
            return th.get('model')
        config = rpc(2, 'config/read', {'cwd':str(Path.cwd()), 'includeLayers':False})['config']
        if config.get('model'):
            return config['model']
        rows = rpc(3, 'model/list', {})['data']
        return next((row.get('model') or row.get('id') for row in rows if row.get('isDefault')), None)


def resume_with_tier(command, tid, prefs, instructions):
    """exec resume cannot set --service-tier. Use turn/start on that same saved CLI thread."""
    with local_rpc(command) as (rpc, read):
        cwd = Path.cwd()
        th = rpc(2, 'thread/read', {'threadId':tid})['thread']
        if th['id'] != tid or not os.path.samefile(th['cwd'], cwd):
            raise RuntimeError('Codex 会话与当前项目不匹配，已停止。')
        if (th.get('status') or {}).get('type') == 'active':
            raise RuntimeError('该 Codex 会话仍在执行，请勿重复启动。')
        tier = 'priority' if prefs['fast']=='on' else None
        resume = dict(threadId=tid, cwd=str(cwd), serviceTier=tier, approvalPolicy='never',
                      sandbox='workspace-write', excludeTurns=True)
        turn = dict(threadId=tid, serviceTier=tier, input=[{'type':'text','text':instructions}])
        if 'model' in prefs:
            resume['model'] = turn['model'] = prefs['model']
        if 'effort' in prefs:
            resume['config'] = {'model_reasoning_effort':prefs['effort']}
            turn['effort'] = prefs['effort']
        result = rpc(3, 'thread/resume', resume)
        if result['thread']['id'] != tid or not os.path.samefile(result['cwd'], cwd):
            raise RuntimeError('恢复的会话与原任务不一致，已停止。')
        actual = result.get('serviceTier')
        if actual not in (('priority','fast') if tier else (None,'default','standard')):
            raise RuntimeError('Codex 未接受 Fast 设置，未启动返工。')
        for option, field in [('model', 'model'), ('effort', 'reasoningEffort')]:
            if option in prefs and result.get(field) != prefs[option]:
                raise RuntimeError(f'Codex 未接受指定的 {option}，未启动返工。')
        turn_id = rpc(4, 'turn/start', turn)['turn']['id']
        last = ''
        while True:
            msg = read()
            params = msg.get('params') or {}
            if params.get('threadId') != tid:
                continue
            if msg.get('method') == 'item/completed' and params.get('turnId') == turn_id:
                item = params['item']
                if item.get('type') == 'agentMessage' and item.get('phase') in (None, 'final_answer'):
                    last = item.get('text', '')
            if msg.get('method') == 'turn/completed' and params['turn']['id'] == turn_id:
                if params['turn']['status'] != 'completed' or not last:
                    detail = (params['turn'].get('error') or {}).get('message', '')
                    raise RuntimeError('返工未完成，先检查项目和任务记录。' + str(detail)[:350])
                return last
