"""Run with python3 tests/test_relay.py. No account, network or live models needed."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = Path(".agents/skills/codex-relay")

# Emulate just the Codex JSONL protocol used by the relay. Log only synthetic inputs.
STUB = r'''#!/usr/bin/env python3
import json, sys, uuid
from pathlib import Path

args = sys.argv[1:]
if args in (["--version"], ["login", "status"]):
    print("offline fixture")
    sys.exit(0)
assert args[:7] == ["-a", "never", "exec", "-s", "workspace-write", "--no-subagents", "--json"]
assert args[-1] == "-"
text = sys.stdin.read()
tid = args[args.index("resume") + 1] if "resume" in args else str(uuid.uuid4())
with Path(__file__).with_name("calls").open("a", encoding="utf-8") as out:
    print(json.dumps([tid, text, args]), file=out)
print(json.dumps(dict(type="thread.started", thread_id=tid)))
if text.endswith("FAIL"):
    print(json.dumps(dict(type="turn.failed", error="offline failure")))
    sys.exit(1)
Path("result.txt").write_text("fixed" if "resume" in args else "ok")
print(json.dumps(dict(type="item.completed", item={"type":"agent_message","text":"offline reply"})))
if not text.endswith("TRUNCATE"):
    print(json.dumps(dict(type="turn.completed")))
'''


class RelayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.project = self.base / "示例 project"
        self.project.mkdir()
        self.env = {
            "PATH": os.path.dirname(sys.executable) + os.pathsep + os.defpath,
            "HOME": str(self.base), "TMPDIR": str(self.base),
            "GIT_CONFIG_NOSYSTEM": "1", "LANG": "en_US.UTF-8",
        }

    def invoke(self, *args, text="", ok=True):
        proc = subprocess.run(args, cwd=self.project, env=self.env, input=text,
                              capture_output=True, encoding="utf-8", timeout=15)
        self.assertEqual(proc.returncode == 0, ok, (proc.stdout, proc.stderr))
        return proc.stdout

    def test_installer(self):
        cmd = ("/bin/bash", ROOT / "安装到项目.command", "--project", self.project)
        self.invoke(*cmd)
        for name in ("SKILL.md", "scripts/relay.py"):
            self.assertEqual((self.project / SKILL / name).read_bytes(),
                             (ROOT / "codex-relay" / name).read_bytes())
        self.invoke(*cmd)
        original = self.project / SKILL / "SKILL.md"
        original.write_text("private changes")
        self.invoke(*cmd, ok=False)
        self.assertEqual(original.read_text(), "private changes")

    def test_installer_rejects_symlink(self):
        outside = self.base / "outside"
        outside.mkdir()
        (self.project / ".agents").symlink_to(outside, target_is_directory=True)
        self.invoke("/bin/bash", ROOT / "安装到项目.command", "--project", self.project, ok=False)
        self.assertEqual(list(outside.iterdir()), [])

    def prepare(self):
        # Patch only the disposable copy. Stop before running if the substitution fails.
        self.script = self.project / SKILL / "scripts" / "relay.py"
        self.script.parent.mkdir(parents=True)
        stub = self.base / "codex-stub"
        stub.write_text(STUB)
        stub.chmod(0o700)
        source = (ROOT / "codex-relay/scripts/relay.py").read_text(encoding="utf-8")
        lines = source.splitlines()
        indices = [n for n, line in enumerate(lines) if line.startswith("CODEX = ")]
        self.assertEqual(len(indices), 1)
        lines[indices[0]] = "CODEX = " + repr(str(stub))
        self.script.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def relay(self, *args, **kwargs):
        return self.invoke(sys.executable, "-I", self.script, *args, **kwargs)

    def exercise(self, git):
        self.prepare()
        self.relay("check")
        self.relay("start", "alpha", text="需求甲 $HOME")
        self.relay("start", "beta", text="需求乙")
        self.relay("review", "alpha", text="意见甲")
        self.relay("fix", "alpha", text="只改甲")
        self.assertEqual(self.relay("list").splitlines(), ["alpha", "beta"])
        self.assertNotIn("意见甲", self.relay("show", "beta"))
        a, b, c = [json.loads(line) for line in (self.base / "calls").read_text().splitlines()]
        self.assertNotEqual(a[0], b[0])
        self.assertEqual(a[0], c[0])
        self.assertIn("resume", c[2])
        self.assertIn("需求甲 $HOME", a[1])
        self.assertIn("意见甲", c[1])
        self.assertIn("只改甲", c[1])
        self.assertNotIn("需求乙", c[1])
        for call in (a, b, c):
            self.assertEqual("--skip-git-repo-check" in call[2], not git)
        record = json.loads(self.relay("show", "alpha"))
        self.assertEqual(record["thread"], a[0])
        first, review, last = record["events"]
        self.assertEqual(review["role"], "审核")
        self.assertEqual(last["report"], "offline reply")
        self.assertIn("result.txt", first["after"])
        if not git:
            self.assertIn("新增", first["after"])
            self.assertIn("可能修改", last["after"])
            self.assertFalse((self.project / ".git").exists())

    def test_plain_folder(self):
        self.exercise(git=False)

    @unittest.skipUnless(shutil.which("git"), "Git unavailable")
    def test_git_folder(self):
        self.invoke("git", "init", "-q")
        self.exercise(git=True)
        self.assertNotIn("alpha.json", self.invoke("git", "status", "--porcelain", "-uall"))

    def test_rejection_and_failure(self):
        self.prepare()
        self.relay("start", "../invalid", text="x", ok=False)
        self.relay("start", "empty", ok=False)
        self.relay("fix", "missing", text="x", ok=False)
        self.assertFalse((self.base / "calls").exists())
        for task in ("fail", "truncate"):
            self.relay("start", task, text=task.upper(), ok=False)
            previous = self.relay("show", task)
            self.assertEqual(json.loads(previous)["events"][-1]["state"], "未完成")
            self.relay("start", task, text="duplicate", ok=False)
            self.assertEqual(previous, self.relay("show", task))


if __name__ == "__main__":
    unittest.main(verbosity=2)
