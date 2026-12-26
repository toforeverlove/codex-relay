"""Project-local bridge for a Gemini conversation in Antigravity."""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import subprocess as sp
import sys
import tempfile
from datetime import datetime
from uuid import UUID

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import selection
from runtime_support import (base_model, codex_command, configure_io, git, is_link, project_lock,
                             resume_with_tier, task_folder)

os.umask(0o077)


def fail(message):
    raise SystemExit(message)


def project():
    cwd = Path.cwd().resolve()
    expected = cwd / '.agents/skills/codex-relay/scripts/relay.py'
    if Path(__file__).resolve() != expected or cwd in (Path(cwd.anchor), Path.home().resolve()):
        fail('请在已安装本技能的具体项目目录下运行。')
    return task_folder(cwd), (cwd / '.git').exists()


def check(is_git):
    command = codex_command()
    print('Codex 入口', command[0], flush=True)
    for a in (['--version'], ['login', 'status']):
        sp.run(command + a, check=True, stdin=sp.DEVNULL, timeout=25)
    print(('Git 项目' if is_git else '普通文件夹') + '模式，Codex 入口可用。未发送任务，模型联网和权限仍需在实际运行时验证。')


def stamp():
    return datetime.now().astimezone().isoformat(timespec='seconds')

def save(path, data):
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as out:
        json.dump(data, out, ensure_ascii=False, indent=2)
    os.replace(out.name, path)

def status():
    return git(Path.cwd(), 'status','--porcelain=v1','--untracked-files=normal','--',
               '.',':(exclude).agents/skills/codex-relay/**')

def snapshot():
    result = {}
    skip = {'.venv', 'venv', '.git', '.svn', '.pytest_cache', '.mypy_cache',
            '__pycache__', '.ruff_cache', 'node_modules', '.codex-relay-local', '.codex-relay-backups'}
    def inaccessible(err):
        result[str(err.filename)] = None
    for base, dirs, files in os.walk('.', onerror=inaccessible):
        dirs[:] = [n for n in dirs if n not in skip and not is_link(Path(base)/n)]
        for name in files:
            p = Path(base) / name
            if name == '.DS_Store':
                continue
            try:
                info = p.lstat()
                if stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode):
                    result[str(p)] = (info.st_size, info.st_mtime_ns, info.st_ctime_ns)
            except OSError:
                result[str(p)] = None
    return result

def changes(old, new):
    out = []
    for p in sorted(set(old) | set(new)):
        if (p in old and old[p] is None) or (p in new and new[p] is None):
            kind = '无法核实'
        elif p not in old:
            kind = '新增'
        elif p not in new:
            kind = '删除'
        elif old[p] != new[p]:
            kind = '可能修改'
        else:
            continue
        out.append(kind + ' ' + json.dumps(p, ensure_ascii=False))
    return '\n'.join(out) or '未检测到文件元数据变化'

def settings(args, data):
    previous = next((e.get('selection', {}) for e in reversed(data['events'])
                     if e['role'] == '执行' and e.get('state') == '返回报告，待审核'), {})
    opts = dict(model=args.model, effort=args.effort, fast=args.fast)
    command = codex_command()
    return selection.resolve(command, previous, opts, args.prefer,
                             lambda: base_model(command, data.get('thread')))


def execute(path, data, prompt, is_git, prefs):
    prior = data.get('thread')
    command = codex_command()
    opts = command + ['-a','never','exec','-s','workspace-write']
    if not prior:
        opts.append('--no-subagents')
    opts += ['--json'] + selection.flags(prefs)
    print(selection.describe(prefs, bool(prior)), flush=True)
    if prior:
        opts += ['resume', str(UUID(prior))]
    if not is_git:
        opts += ['--skip-git-repo-check']
    opts.append('-')
    prior_review = next((x['text'] for x in reversed(data['events']) if x['role']=='审核'), '')
    instructions = ('你是本项目的 Codex 执行方。只处理获授权的实现与本地验证。不要递归调用 codex-relay、'
        '额外助手或新的 AI 会话。保留用户原有改动，遵循项目规则。不得提交、推送、部署、访问凭证、'
        '修改交接记录或自行扩大权限。遇到阻塞说明原因。最后以中文写明改动文件、实际测试结果、'
        '失败项及仍需核实的内容，勿粘贴源码。\n')
    if prior and prior_review:
        instructions += '\n前次审核意见（参考证据，以本次授权为准）\n' + prior_review + '\n'
    instructions += '\n本次任务\n' + prompt
    baseline = None if is_git else snapshot()
    step = dict(role='执行', at=stamp(), text=prompt, selection=prefs,
                before=status() if is_git else '普通文件夹，已记录执行前的文件元数据', state='执行中或中断')
    data['events'].append(step)
    save(path, data)
    print('正在交给本机 Codex，任务编号', path.stem, flush=True)
    if prior and 'fast' in prefs:
        try:
            last = resume_with_tier(command, str(UUID(prior)), prefs, instructions)
            ok = True
        except (OSError, RuntimeError, ValueError, KeyError, sp.SubprocessError) as ex:
            print('Codex 续接未完成。' + str(ex), file=sys.stderr)
            last, ok = '', False
    else:
        last, ok = run_exec(opts, instructions, path, data)
    step.update(state='返回报告，待审核' if ok else '未完成', report=last, after=status() if is_git else changes(baseline, snapshot()))
    save(path, data)
    if is_git:
        print('执行前 Git 状态\n' + (step['before'] or '干净') + '\n当前 Git 状态\n' + (step['after'] or '干净'))
    else:
        print('普通文件夹，本次运行期间检测到的变动（请逐项核实）\n' + step['after'])
    if last:
        print('Codex 返回的报告，需独立核查\n' + last)
    if not ok:
        raise SystemExit(1)

def run_exec(opts, instructions, path, data):
    last = ''
    completed = False
    error = ''
    with tempfile.TemporaryFile() as inp, tempfile.TemporaryFile() as err:
        inp.write(instructions.encode())
        inp.seek(0)
        with sp.Popen(opts, stdin=inp, stdout=sp.PIPE, stderr=err, text=True,
                      encoding='utf-8', errors='replace') as proc:
            for line in proc.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                kind = event.get('type')
                if kind == 'thread.started':
                    tid = str(UUID(event['thread_id']))
                    if data.get('thread') and data['thread'] != tid:
                        proc.terminate()
                        fail('Codex 返回的会话编号与记录不符，已停止，请检查项目。')
                    data['thread'] = tid
                    save(path, data)
                elif kind == 'turn.completed':
                    completed = True
                elif kind == 'turn.failed':
                    error = str(event.get('error') or '执行失败')[:500]
                elif kind == 'item.completed':
                    item = event.get('item', {})
                    if item.get('type') == 'agent_message':
                        last = item.get('text','')
        ok = proc.returncode == 0 and completed and not error and last and data.get('thread')
        if not ok:
            err.seek(0)
            print('未取得完整结果。请先核查工作区，再决定是否续做。', file=sys.stderr)
            print(error or err.read().decode(errors='replace')[-650:], file=sys.stderr)
    return last, ok


def main():
    configure_io()
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['check','list','show','review','start','fix','models','preview'])
    parser.add_argument('task', nargs='?')
    parser.add_argument('--input-file', type=Path, help='UTF-8 交接说明文件，替代标准输入')
    parser.add_argument('--model')
    parser.add_argument('--effort')
    parser.add_argument('--fast')
    parser.add_argument('--prefer', help='独立的自然语言执行偏好，不包含任务正文')
    args = parser.parse_args()
    if args.action not in ('start', 'fix', 'preview') and any(
            x is not None for x in (args.model, args.effort, args.fast, args.prefer)):
        parser.error('执行偏好仅用于 start、fix 或 preview。')
    if args.input_file and args.action not in ('start', 'fix', 'review'):
        parser.error('--input-file 仅用于 start、fix 和 review。')
    private, is_git = project()
    if args.action == 'models':
        print(selection.available(selection.catalog(codex_command())))
        return
    if args.action == 'preview' and not args.task:
        print(selection.describe(settings(args, {'events': []})))
        return
    if args.action == 'check':
        check(is_git)
        return
    if private.is_symlink():
        fail('任务记录目录不能是符号链接。')
    if args.action == 'list':
        print('\n'.join(sorted(p.stem for p in private.glob('*.json'))) or '暂无任务')
        return
    if not re.fullmatch('[a-z0-9][a-z0-9_-]{0,55}', args.task or ''):
        fail('请提供任务短编号，使用小写英文、数字、短横线或下划线。')
    if re.fullmatch(r'con|prn|aux|nul|com[1-9]|lpt[1-9]', args.task):
        fail('请勿使用 Windows 保留文件名作为任务编号。')
    path = private / (args.task + '.json')
    if path.is_symlink():
        fail('记录路径异常。')
    if args.action in ('show','preview'):
        if not path.exists():
            fail('项目中没有该编号。')
        if args.action == 'preview':
            data = json.loads(path.read_text(encoding='utf-8'))
            print(selection.describe(settings(args, data), True))
        else:
            print(path.read_text(encoding='utf-8'))
        return
    if args.input_file:
        if not args.input_file.is_file():
            fail('交接文件不存在。')
        body = args.input_file.read_text(encoding='utf-8-sig').strip()
    else:
        body = sys.stdin.read().lstrip('\ufeff').strip()
    if not body:
        fail('交接内容为空。')
    private.mkdir(exist_ok=True, mode=0o700)
    with project_lock(private):
        if private.name == '.codex-relay-local':
            ignore = private / '.gitignore'
            if not ignore.exists():
                with ignore.open('x', encoding='utf-8') as ignored:
                    ignored.write('*\n')
        if args.action == 'start':
            if path.exists():
                fail('编号已存在，请先查看对应记录，勿覆盖。')
            data = {'events': []}
        else:
            if not path.exists():
                fail('找不到该编号，请核对项目和任务。')
            data = json.loads(path.read_text(encoding='utf-8'))
            if args.action == 'review':
                data['events'].append(dict(role='审核', at=stamp(), text=body))
                save(path,data)
                print('已记录审核意见',args.task)
                return
            if not data.get('thread'):
                fail('尚未取得有效的 Codex 会话编号，请核实已产生的改动后重新交接。')
        execute(path, data, body, is_git, settings(args, data))

if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, ValueError) as ex:
        fail(str(ex))
    except (OSError, sp.SubprocessError) as ex:
        fail('本次交接未完成，请检查权限、项目目录与可执行文件。' + str(ex))
