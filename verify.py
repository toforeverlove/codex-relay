"""Read-only comparison of a relay task and the local Codex thread."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import subprocess as sp
import sys
from threading import Thread
from time import monotonic
import unicodedata
from uuid import UUID

# Only use the helper bundled with this verifier, never the selected project's code.
PACKAGE = Path(__file__).resolve().parent
SUPPORT = PACKAGE / "codex-relay" / "scripts"
if not (SUPPORT / "runtime_support.py").is_file():
    sys.exit("请完整解压 Codex Relay 安装包，保留核验器和技能目录的相对位置。")
sys.dont_write_bytecode = True
sys.path.insert(0, str(SUPPORT))
try:
    from runtime_support import codex_command, configure_io, is_link, task_folder
finally:
    sys.path.pop(0)


@contextmanager
def client(timeout=25):
    """Use a reader thread so Windows can time out while waiting on a pipe."""
    proc = sp.Popen([*codex_command(), "app-server", "--stdio"], cwd=PACKAGE,
                    stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.DEVNULL,
                    encoding="utf-8", errors="replace")
    deadline = monotonic() + timeout
    lines = Queue()

    def drain():
        try:
            with proc.stdout as stream:
                for line in stream:
                    lines.put(line)
        finally:
            lines.put(None)

    reader = Thread(target=drain, daemon=True)
    reader.start()

    def rpc(number, method, params):
        request = {"method": method, "params": params}
        if number is not None:
            request["id"] = number
        proc.stdin.write(json.dumps(request) + "\n")
        proc.stdin.flush()
        if number is None:
            return
        while True:
            try:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise Empty
                line = lines.get(timeout=remaining)
            except Empty:
                raise TimeoutError("读取本机 Codex 会话超时。") from None
            if line is None:
                raise RuntimeError("本机 Codex 未响应，请检查版本和 app-server 是否可用。")
            obj = json.loads(line)
            if obj.get("id") != number or "method" in obj:
                continue
            if "error" in obj:
                raise RuntimeError("Codex 未能读取该会话或轮次。请检查任务是否结束、会话是否仍在本机。")
            return obj["result"]

    try:
        rpc(1, "initialize", {"clientInfo": {"name": "relay_check", "title": "Relay Verification",
                                              "version": "1.2.0"}})
        rpc(None, "initialized", {})
        yield rpc
    finally:
        try:
            proc.stdin.close()
        except OSError:
            pass
        try:
            # Leave time for the Windows .cmd wrapper to wait for the native CLI.
            proc.wait(timeout=5 if os.name == 'nt' else 1)
        except sp.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3)
        reader.join(timeout=1)


def clean(value):
    return unicodedata.normalize("NFC", value.replace("\r\n", "\n").strip())


def settings_summary(steps, thread, historical=False):
    """Local per-execution requests and the current thread snapshot are distinct."""
    def field(value, fallback):
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())
        return fallback

    lines = ["交接请求（本地记录）"]
    for number, step in enumerate(steps, 1):
        label = "本轮" if number == len(steps) else f"第 {number} 轮"
        selection = step.get("selection")
        if not isinstance(selection, dict):
            lines.append(f"{label}  未记录请求参数")
            continue
        model = field(selection.get("model"), "未指定")
        effort = field(selection.get("effort"), "未指定")
        fast = {"on": "请求开启", "off": "请求关闭"}.get(str(selection.get("fast")), "未指定")
        lines.append(f"{label}  模型 {model} · 推理强度 {effort} · Fast {fast}")
    if any("未指定" in line for line in lines):
        lines.append("未指定的参数由 Codex CLI 或原会话决定。")

    model = field(thread.get("model"), "未返回")
    effort = field(thread.get("reasoningEffort"), "未返回")
    tier = field(thread.get("serviceTier"), "未返回")
    lines.append(f"会话当前配置（Codex 返回）  模型 {model} · 推理强度 {effort} · 服务层 {tier}")
    if historical:
        lines.append("匹配的是历史轮次，不能用当前配置推断该轮的实际设置。")
    lines.append("以上信息无法确认本轮 Fast 是否生效或实际计费档位。")
    return "\n".join(lines) + "\n"


def compare(rpc, project, record):
    tid = str(UUID(record["thread"]))
    events = record["events"]
    steps = [i for i, event in enumerate(events) if event.get("role") == "执行"]
    if not steps:
        return False, "没有执行记录。"
    step = events[steps[-1]]
    prompt, reply = clean(step.get("text", "")), clean(step.get("report", ""))
    thread = rpc(2, "thread/read", {"threadId": tid})["thread"]
    if thread["id"] != tid or not thread.get("cwd") or not os.path.samefile(thread["cwd"], project):
        return False, "会话编号或项目目录不符，不能确认本次调用。"
    info = "Codex 会话  " + tid + "\n"
    if not prompt or not reply or step.get("state") != "返回报告，待审核":
        return False, info + "找到了 Codex 会话，尚无完整的执行报告。任务可能仍在执行或已经中断。"
    turns = rpc(3, "thread/turns/list", {"threadId": tid, "itemsView": "full",
                                         "limit": 10, "sortDirection": "desc"})["data"]
    for position, turn in enumerate(turns):
        if turn["status"] != "completed":
            continue
        items = turn["items"]
        sent = "\n".join(clean(c.get("text", "")) for i in items if i.get("type") == "userMessage"
                         for c in i.get("content", []) if c.get("type") == "text")
        answers = [clean(i.get("text", "")) for i in items if i.get("type") == "agentMessage"
                   and i.get("phase") in ("final_answer", None)]
        suffix = "\n本次任务\n" + prompt
        if not (sent == prompt or sent.endswith((suffix, suffix + "\n</stdin>"))):
            continue
        if not answers or answers[-1] != reply:
            continue
        commands = [i for i in items if i.get("type") == "commandExecution"]
        ok = sum(i.get("status") == "completed" and i.get("exitCode") == 0 for i in commands)
        failed = sum(i.get("status") == "failed" or i.get("exitCode") not in (None, 0)
                     for i in commands)
        proof = (f"终端命令共 {len(commands)} 条，成功 {ok} 条，失败 {failed} 条，"
                 f"其他 {len(commands)-ok-failed} 条。" if commands else "本轮没有终端命令记录。")
        reviewed = any(e.get("role") == "审核" and e.get("text") for e in events[steps[-1]+1:])
        review = "已记录审核意见。" if reviewed else "本轮还没有保存审核意见。"
        settings = settings_summary([events[i] for i in steps], thread, historical=position > 0)
        return True, ("已核实 Codex 收到任务并完成回复。\n项目、会话编号、任务正文和回执均匹配。\n"
                      + info + settings + proof + "\n" + review + "此工具无法确认审核模型的身份。"
                      + "\n\nCodex 会话中的回复节选\n" + answers[-1][:380])
    return False, info + "最近 10 轮中未找到任务正文和回执同时匹配的已完成轮次，暂时不能确认。"


def verify(project, task=None, chooser=None):
    local = task_folder(project)
    files = sorted((p for p in local.glob("*.json") if re.fullmatch("[a-z0-9][a-z0-9_-]{0,55}", p.stem)
                    and not is_link(p) and p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        return False, "当前项目暂无交接任务。请先在 Antigravity 中发起一次实际交接，待回复结束后再试。"
    names = [p.stem for p in files]
    if task is None:
        if len(files) == 1:
            task = names[0]
        elif chooser:
            task = chooser(names)
    if task not in names:
        return False, "请用 --task 指定本项目的任务编号。可选编号为 " + "、".join(names)
    record = json.loads(files[names.index(task)].read_text(encoding="utf-8"))
    head = project.name + "  ·  " + task + "\n\n"
    if not record.get("thread"):
        return False, head + "还没有收到 Codex 会话编号。请查看 Antigravity 终端中的执行结果。"
    with client() as rpc:
        ok, message = compare(rpc, project, record)
    return ok, head + message


class MacDialogs:
    @staticmethod
    def run(lines, *args):
        cmd = ["/usr/bin/osascript"]
        for line in lines:
            cmd.extend(["-e", line])
        result = sp.run(cmd + list(args), capture_output=True, encoding="utf-8")
        if result.returncode:
            if "-128" in result.stderr:
                raise SystemExit(0)
            raise RuntimeError("无法打开系统弹窗，请使用 --project 和 --task 在终端核验。")
        return result.stdout.rstrip("\n")

    def folder(self):
        return self.run(['POSIX path of (choose folder with prompt "选择执行 codex-relay 任务的项目根文件夹")'])

    def choose(self, names):
        return self.run(["on run argv",
                         'set sel to choose from list argv with title "核验 Codex" with prompt "选择任务编号（最新在前）" default items {item 1 of argv}',
                         'if sel is false then return ""', "return item 1 of sel", "end run"], *names) or sys.exit(0)

    def show(self, text):
        self.run(["on run argv", 'display dialog (item 1 of argv) with title "Codex 交接核验" buttons {"好"} default button "好"',
                  "end run"], text)


class WindowsDialogs:
    def __init__(self):
        try:
            import tkinter as tk
            from tkinter import filedialog, messagebox, ttk
            self.root = tk.Tk()
            self.root.withdraw()
        except ImportError:
            raise RuntimeError("没有找到 Tk。请使用带 Tcl/Tk 的 Python 或通过 --project 和 --task 核验。") from None
        except tk.TclError:
            raise RuntimeError("无法打开窗口，请通过 --project 和 --task 核验。") from None
        self.tk, self.ttk = tk, ttk
        self.dialog, self.messagebox = filedialog, messagebox

    def folder(self):
        return self.dialog.askdirectory(parent=self.root, mustexist=True, title="选择执行交接的项目根文件夹") or sys.exit(0)

    def choose(self, names):
        window = self.tk.Toplevel(self.root)
        window.title("选择任务编号（最新在前）")
        combo = self.ttk.Combobox(window, values=names, state="readonly", width=56)
        combo.pack(padx=16, pady=16)
        combo.current(0)
        chosen = []

        def confirm(event=None):
            chosen.append(combo.get())
            window.destroy()

        self.ttk.Button(window, text="核验", command=confirm).pack(pady=(0, 16))
        window.bind("<Return>", confirm)
        window.bind("<Escape>", lambda event: window.destroy())
        self.root.wait_window(window)
        return chosen[0] if chosen else sys.exit(0)

    def show(self, text):
        self.messagebox.showinfo("Codex 交接核验", text, parent=self.root)


def main(argv=None):
    configure_io()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, help="指定项目后禁用图形界面")
    parser.add_argument("--task", help="指定要核验的任务编号")
    args = parser.parse_args(argv)
    if args.task and not args.project:
        parser.error("--task 需要配合 --project 使用。")
    ui = None
    ok = False
    try:
        if args.project is None:
            ui = MacDialogs() if sys.platform == "darwin" else WindowsDialogs()
            args.project = Path(ui.folder())
        project = args.project.resolve(strict=True)
        if not project.is_dir():
            raise ValueError("无效项目路径")
        ok, message = verify(project, args.task, ui.choose if ui else None)
    except (TimeoutError, RuntimeError) as err:
        message = "暂未核实。" + str(err)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, sp.SubprocessError):
        message = "暂未核实。请检查项目路径、Codex 和本地任务记录，并在执行结束后重试。"
    message = "".join(c for c in message if c == "\n" or c.isprintable())
    print(message, flush=True)
    if ui:
        ui.show(message)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
