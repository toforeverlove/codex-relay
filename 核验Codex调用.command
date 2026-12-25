#!/bin/bash
cd / || exit 1
exec /usr/bin/python3 -I - <<'VERIFY'
import json, subprocess as sp, os, re, signal, sys, unicodedata
from pathlib import Path
from uuid import UUID
from contextlib import contextmanager

CODEX = '/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex'
@contextmanager
def client():
    def timeout(*args):
        raise TimeoutError('读取本机 Codex 会话超时。')
    signal.signal(signal.SIGALRM,timeout)
    proc=sp.Popen([CODEX,'app-server','--stdio'],cwd='/',stdin=sp.PIPE,stdout=sp.PIPE,
                  stderr=sp.DEVNULL,encoding='utf-8',errors='replace')
    def rpc(i,method,params):
        q={'method':method,'params':params}
        if i is not None:
            q['id']=i
        proc.stdin.write(json.dumps(q)+'\n')
        proc.stdin.flush()
        if i is None:
            return
        for line in proc.stdout:
            msg=json.loads(line)
            if msg.get('id')!=i or 'method' in msg:
                continue
            if 'error' in msg:
                raise RuntimeError('Codex 未能读取该会话或轮次。请检查任务是否结束、会话是否仍在本机。')
            return msg['result']
        raise RuntimeError('没有收到本机 Codex 的响应。')
    try:
        signal.alarm(25)
        rpc(1,'initialize',{'clientInfo':{'name':'relay_check','title':'Relay Verification','version':'1.0'}})
        rpc(None,'initialized',{})
        yield rpc
    finally:
        signal.alarm(0)
        proc.stdin.close()
        try:
            proc.wait(timeout=2)
        except sp.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except sp.TimeoutExpired:
                proc.kill()
                proc.wait()
        proc.stdout.close()

def project_folder():
    result=sp.run(['/usr/bin/osascript','-e',
        'POSIX path of (choose folder with prompt "选择执行 codex-relay 任务的项目根文件夹")'],
        capture_output=True,text=True)
    if result.returncode or not result.stdout.strip():
        sys.exit(0)
    return Path(result.stdout.rstrip('\n')).resolve(strict=True)

def task_folder(project):
    local=project/'.codex-relay-local'
    if local.is_symlink():
        raise RuntimeError('本地记录目录不能是符号链接。')
    if not (project/'.git').exists() or (local/'.gitignore').is_file():
        return local
    # A linked worktree has a .git file pointing to its own metadata directory.
    path=sp.check_output(['/usr/bin/git','--no-optional-locks','-C',str(project),
                          'rev-parse','--absolute-git-dir'],text=True,timeout=10)
    return Path(path.rstrip('\n'))/'codex-relay'

def clean(s):
    return unicodedata.normalize('NFC',str(s).replace('\r\n','\n').strip())

def compare(rpc, project, record):
    tid = str(UUID(record['thread']))
    steps = [i for i,e in enumerate(record['events']) if e.get('role')=='执行']
    if not steps:
        return '没有执行记录。'
    step = record['events'][steps[-1]]
    prompt,reply = clean(step.get('text','')),clean(step.get('report',''))
    th = rpc(2,'thread/read',{'threadId':tid})['thread']
    if th['id']!=tid or not th.get('cwd') or not os.path.samefile(th['cwd'],project):
        return '会话编号或项目目录不符，不能确认本次调用。'
    info = 'Codex 会话  ' + tid + '\n'
    if not prompt or not reply or step.get('state')!='返回报告，待审核':
        return info+'找到了 Codex 会话，尚无完整的执行报告。任务可能仍在执行或已经中断。'
    turns = rpc(3,'thread/turns/list',{'threadId':tid,'itemsView':'full','limit':10,'sortDirection':'desc'})['data']
    for turn in turns:
        if turn['status']!='completed':
            continue
        items=turn['items']
        sent='\n'.join(clean(c.get('text','')) for i in items if i.get('type')=='userMessage'
                       for c in i.get('content',[]) if c.get('type')=='text')
        answers=[clean(i.get('text','')) for i in items if i.get('type')=='agentMessage' and
                 i.get('phase') in ('final_answer',None)]
        matches=(sent==prompt or sent.endswith('\n本次任务\n'+prompt)
                 or sent.endswith('\n本次任务\n'+prompt+'\n</stdin>'))
        if not matches or not answers or answers[-1]!=reply:
            continue
        cmds=[i for i in items if i.get('type')=='commandExecution']
        ok=sum(i.get('status')=='completed' and i.get('exitCode')==0 for i in cmds)
        failed=sum(i.get('status')=='failed' or i.get('exitCode') not in (None,0) for i in cmds)
        proof=(f'终端命令共 {len(cmds)} 条，成功 {ok} 条，失败 {failed} 条，其他 {len(cmds)-ok-failed} 条。'
               if cmds else '本轮没有终端命令记录。')
        reviews=record['events'][steps[-1]+1:]
        review=('已记录审核意见。' if any(e.get('role')=='审核' and e.get('text') for e in reviews)
                else '本轮还没有保存审核意见。')
        review+='此工具无法确认审核模型的身份。'
        return ('已核实 Codex 收到任务并完成回复。\n项目、会话编号、任务正文和回执均匹配。\n'
                +info+proof+'\n'+review+'\n\nCodex 会话中的回复节选\n'+answers[-1][:380])
    return info+'最近 10 轮中未找到任务正文和回执同时匹配的已完成轮次，暂时不能确认。'

def choose(names):
    if len(names)==1:
        return names[0]
    script = ['on run argv','set sel to choose from list argv with title "核验 Codex" with prompt "选择任务编号（最新在前）" default items {item 1 of argv}','if sel is false then return ""','return item 1 of sel','end run']
    cmd=['/usr/bin/osascript']
    for part in script:
        cmd.extend(['-e',part])
    result=sp.run(cmd+names,capture_output=True,text=True)
    name=result.stdout.strip()
    if name not in names:
        sys.exit(0)
    return name

def verify(project):
    local=task_folder(project)
    if local.is_symlink():
        return '任务记录目录异常，未读取。'
    files=sorted((p for p in local.glob('*.json') if re.fullmatch('[a-z0-9][a-z0-9_-]{0,55}',p.stem)
                  and not p.is_symlink() and p.is_file()),key=lambda p:p.stat().st_mtime,reverse=True)
    if not files:
        return '当前项目暂无交接任务。请先在 Antigravity 中发起一次实际交接，待回复结束后再试。'
    name=choose([p.stem for p in files])
    record=json.loads((local/(name+'.json')).read_text(encoding='utf-8'))
    head=project.name+'  ·  '+name+'\n\n'
    if not record.get('thread'):
        return head+'还没有收到 Codex 会话编号。请查看 Antigravity 终端中的执行结果。'
    with client() as rpc:
        return head + compare(rpc,project,record)

def main():
    try:
        message=verify(project_folder())
    except (TimeoutError,RuntimeError) as err:
        message='暂未核实。'+str(err)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,sp.SubprocessError):
        message='暂未核实。请确认本机 ChatGPT 应用和任务记录都可用，并在执行结束后重试。'
    message=''.join(ch for ch in message if ch=='\n' or ch.isprintable())
    print(message,flush=True)
    sp.run(['/usr/bin/osascript','-e','on run argv','-e','display dialog (item 1 of argv) with title "Codex 交接核验" buttons {"好"} default button "好"','-e','end run',message])

if __name__=='__main__':
    main()

VERIFY
