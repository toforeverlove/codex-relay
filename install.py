"""Install the project-local skill without changing the project's Git settings."""
import argparse
import hashlib
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parent / "codex-relay"
FILES = ("SKILL.md", "scripts/relay.py", "scripts/runtime_support.py", "scripts/selection.py")
# SHA-256 of the exact skill files in the v1.0.0 and v1.1.0 release archives.
LEGACY = {
    "v1.0.0": {
        "SKILL.md": "206cdac1c80fb00fcdb52e26843609e14cb7c78e70d86225a5283bb3a77a5244",
        "scripts/relay.py": "a6d8926b3a0abdc23ff6ac8e3db629843b6233e810a43f2e6535c39bf67a4133",
    },
    "v1.1.0": {
        "SKILL.md": "fc865b06dc2e81c53e1180c06a38569bf9ee512ac44149d90e3b1f3de92157cc",
        "scripts/relay.py": "48504f9ac1df4cabbcee2f435af391d356d3fb693a643b8bce4a3b72efea4ef8",
        "scripts/runtime_support.py": "d6c61181ab78dd0bdb48c10798aa15068dafb4f2c28e036635674b18a925c90a",
    },
}


class LegacyInstall(ValueError):
    """Only an exact match can use the backup-and-upgrade path."""

    def __init__(self, version, dest):
        self.version = version
        super().__init__(f"检测到原版 {version}。使用 --upgrade 可先备份再升级。\n{dest}")


def check_path(path):
    try:
        meta = path.lstat()
    except FileNotFoundError:
        return
    # is_symlink alone misses Windows directory junctions on older Python versions.
    if stat.S_ISLNK(meta.st_mode) or getattr(meta, "st_reparse_tag", 0) == 0xA0000003:
        raise ValueError(f"路径包含符号链接或目录联接，已停止。\n{path}")


def check_tree(base):
    for rel in (".", "scripts", *FILES):
        check_path(base / rel)


def layout_matches(dest, files):
    # Include dotfiles. Never silently replace a user's extra file or directory.
    if not dest.is_dir() or not (dest / "scripts").is_dir():
        return False
    if {p.name for p in dest.iterdir()} != {"SKILL.md", "scripts"}:
        return False
    scripts = {"scripts/" + p.name for p in (dest / "scripts").iterdir()}
    return scripts == set(files) - {"SKILL.md"} and all((dest / name).is_file() for name in files)


def legacy_version(dest):
    for version, files in LEGACY.items():
        if layout_matches(dest, files) and all(
                hashlib.sha256((dest / name).read_bytes()).hexdigest() == digest
                for name, digest in files.items()):
            return version
    return None


def reserve_backup(folder, version):
    root = folder / ".codex-relay-backups"
    check_path(root)
    root.mkdir(mode=0o700, exist_ok=True)
    ignore = root / ".gitignore"
    check_path(ignore)
    if not ignore.exists():
        with ignore.open("x", encoding="utf-8") as stream:
            stream.write("*\n")
    return Path(tempfile.mkdtemp(dir=root, prefix=version + "-")) / "codex-relay"


def install(folder, upgrade=False):
    if not folder.is_absolute() or not folder.is_dir():
        raise ValueError("请提供已存在的项目根文件夹的绝对路径。")
    check_path(folder)
    folder = folder.resolve(strict=True)
    if folder == folder.parent or folder == Path.home().resolve():
        raise ValueError("请选择具体项目，不能选择整个用户目录或磁盘。")
    check_tree(SOURCE)
    if not all((SOURCE / rel).is_file() for rel in FILES):
        raise ValueError("安装包缺少技能文件，请完整解压。")

    dest = folder / ".agents" / "skills" / "codex-relay"
    check_path(dest.parent.parent)
    check_path(dest.parent)
    check_tree(dest)
    version = None
    if dest.exists():
        if layout_matches(dest, FILES) and all(
                (dest / rel).read_bytes() == (SOURCE / rel).read_bytes() for rel in FILES):
            return f"四个技能文件均已安装且与本版本一致，没有改动。\n{dest}"
        version = legacy_version(dest)
        if not version:
            raise ValueError(f"已有本地修改、额外文件或其他版本。已保留原目录，请先备份并核对。\n{dest}")
        if not upgrade:
            raise LegacyInstall(version, dest)

    dest.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".relay-install-") as tmp:
        staged = Path(tmp) / "codex-relay"
        (staged / "scripts").mkdir(parents=True)
        for rel in FILES:
            shutil.copyfile(SOURCE / rel, staged / rel)
        check_tree(dest)
        if version:
            if legacy_version(dest) != version:
                raise ValueError("原目录内容已变化，请核对后再试。")
            backup = reserve_backup(folder, version)
            dest.rename(backup)
        elif dest.exists():
            raise ValueError("目标目录已变化，请核对后再试。")
        try:
            staged.rename(dest)
        except OSError:
            if backup:
                try:
                    backup.rename(dest)
                except OSError as exc:
                    raise RuntimeError(f"旧版本仍在备份目录，请手动恢复。\n{backup}") from exc
            raise
    message = f"已安装到 {dest}"
    if backup:
        message += f"\n原版已备份到 {backup}"
    return message + "\n重新打开 Antigravity 项目，选择 Gemini，输入 /codex-relay 只检查环境，不执行任务。"


def dialog(action, text):
    """Keep GUI dependencies optional for non-interactive installations."""
    if sys.platform == "darwin":
        commands = {
            "choose": "POSIX path of (choose folder with prompt (item 1 of argv))",
            "upgrade": 'button returned of (display dialog (item 1 of argv) buttons {"取消", "备份并升级"} default button "取消")',
            "info": 'display dialog (item 1 of argv) with title "Codex Relay" buttons {"好"} default button "好"',
        }
        result = subprocess.run(["/usr/bin/osascript", "-e", "on run argv", "-e",
                                 commands[action], "-e", "end run", text],
                                capture_output=True, encoding="utf-8")
        if result.returncode and "-128" not in result.stderr:
            raise RuntimeError("无法打开对话框，请通过 --project 指定项目路径。")
        answer = result.stdout.rstrip("\n")
        return answer == "备份并升级" if action == "upgrade" else answer
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox
        try:
            window = tk.Tk()
        except tk.TclError as exc:
            raise RuntimeError("Tk unavailable") from exc
        window.withdraw()
    except (ImportError, RuntimeError):
        if action == "choose":
            return input("Project folder (absolute path): ").strip().strip('"')
        if action == "upgrade":
            return input(text + " [y/N] ").lower() == "y"
        return False
    try:
        if action == "choose":
            return filedialog.askdirectory(parent=window, title=text, mustexist=True)
        if action == "upgrade":
            return messagebox.askyesno("Codex Relay", text, parent=window, default="no")
        messagebox.showinfo("Codex Relay", text, parent=window)
    finally:
        window.destroy()


def main():
    parser = argparse.ArgumentParser(description="在指定项目中安装 Codex Relay。")
    parser.add_argument("--project", type=Path, help="已有项目的绝对路径，省略时弹出选择框。")
    parser.add_argument("--upgrade", action="store_true", help="仅备份并升级未改动的 v1.0.0 或 v1.1.0。")
    args = parser.parse_args()
    interactive = args.project is None
    try:
        folder = args.project or dialog("choose", "请选择可信项目的根文件夹")
        if not folder:
            return 0
        try:
            text = install(Path(folder), args.upgrade)
        except LegacyInstall as legacy:
            if not interactive:
                raise
            if not dialog("upgrade", f"在 {folder} 中检测到原版 {legacy.version}。\n要备份旧技能到项目下的 .codex-relay-backups 并升级吗？"):
                return 0
            text = install(Path(folder), upgrade=True)
        code = 0
    except (ValueError, OSError, RuntimeError, EOFError) as exc:
        text = f"安装未完成。\n{exc}"
        code = 1
    print(text, flush=True)
    if interactive:
        dialog("info", text)
    return code


if __name__ == "__main__":
    sys.exit(main())
