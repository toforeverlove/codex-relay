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
