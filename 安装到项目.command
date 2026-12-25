#!/bin/bash
set -eu
package_dir="$(cd "$(dirname "$0")" && pwd -P)"
exec /usr/bin/python3 -I - "$package_dir" "$@" <<'PY'
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

package = Path(sys.argv[1])
parser = argparse.ArgumentParser(prog="安装到项目.command")
parser.add_argument("--project", type=Path, help="已有项目的绝对路径。省略后在 Finder 中选择。")
args = parser.parse_args(sys.argv[2:])
files = ("SKILL.md", "scripts/relay.py")


def notify(text):
    print(text, flush=True)
    if args.project is None:
        subprocess.run(["/usr/bin/osascript", "-e", "on run argv", "-e",
                        'display dialog (item 1 of argv) with title "Codex Relay" buttons {"好"} default button "好"',
                        "-e", "end run", text])


def choose_folder():
    result = subprocess.run(["/usr/bin/osascript", "-e",
                             'POSIX path of (choose folder with prompt "请选择可信项目的根文件夹。普通文件夹和 Git 仓库都可以。")'],
                            capture_output=True, text=True)
    if result.returncode or not result.stdout.strip():
        if "-128" in result.stderr:
            sys.exit(0)
        raise ValueError("无法打开选择器，请改用手动复制安装。")
    return Path(result.stdout.rstrip("\n"))


def install(folder):
    if not folder.is_absolute() or not folder.is_dir():
        raise ValueError("请提供已存在的项目根文件夹的绝对路径。")
    folder = folder.resolve(strict=True)
    if folder in (Path("/"), Path.home().resolve()):
        raise ValueError("请选择具体项目，不能选择整个用户目录或磁盘。")
    source = package / "codex-relay"
    if any((source / rel).is_symlink() or not (source / rel).is_file() for rel in files):
        raise ValueError("安装包缺少技能文件或文件异常，请完整解压。")
    dest = folder
    for name in (".agents", "skills", "codex-relay"):
        dest = dest / name
        if dest.is_symlink():
            raise ValueError("目标路径含符号链接，已停止，未覆盖文件。")
    if dest.exists():
        if (dest.is_dir() and not (dest / "scripts").is_symlink()
                and all((dest / rel).is_file() and not (dest / rel).is_symlink()
                        and (dest / rel).read_bytes() == (source / rel).read_bytes()
                        for rel in files)):
            return "已安装，两份核心文件与本版本一致。没有改动。\n" + str(dest)
        raise ValueError("项目中已有不同版本或不完整的技能目录。已保留原文件，请先备份并核对差异。\n" + str(dest))
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".relay-install-") as tmp:
        staged = Path(tmp) / "codex-relay"
        (staged / "scripts").mkdir(parents=True)
        for rel in files:
            shutil.copyfile(source / rel, staged / rel)
        if dest.exists() or dest.is_symlink():
            raise ValueError("目标目录已变化，请核对后再试。")
        staged.rename(dest)
    return "已安装到 " + str(dest) + "\n在 Antigravity 中重新打开该项目，选择 Gemini，输入 /codex-relay 只检查环境，不执行任务。"


try:
    notify(install(args.project if args.project is not None else choose_folder()))
except (ValueError, OSError, RuntimeError) as exc:
    notify("安装未完成。\n" + str(exc))
    sys.exit(1)
PY
