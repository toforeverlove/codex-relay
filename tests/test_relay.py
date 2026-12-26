"""Exercise disposable copies of the relay against a local synthetic Codex."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "codex-relay" / "scripts"

# This is executed by Python, so it needs neither a shebang nor a shell wrapper.
STUB = r'''
import json, sys, time, uuid
from pathlib import Path

base = Path(__file__).parent
args = sys.argv[1:]
if args in (["--version"], ["login", "status"]):
    with (base / "checks").open("a", encoding="utf-8") as out:
        print(" ".join(args), file=out)
    print("offline fixture")
    sys.exit(0)

if args[:2] == ["debug", "models"]:
    print(json.dumps({"models": [
        {"slug": "gpt-6.3-astra", "display_name": "GPT-6.3-Astra", "visibility": "list",
         "supported_reasoning_levels": [{"effort": e} for e in ("high", "medium", "ultra")],
         "additional_speed_tiers": ["fast"]},
        {"slug": "gpt-example", "display_name": "GPT Example", "visibility": "list",
         "supported_reasoning_levels": [{"effort": "medium"}], "additional_speed_tiers": []},
    ]}))
    sys.exit(0)

def emit(**event):
    sys.stdout.buffer.write((json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()

text = sys.stdin.buffer.read().decode("utf-8")
tid = args[args.index("resume") + 1] if "resume" in args else str(uuid.uuid4())
with (base / "calls").open("a", encoding="utf-8") as out:
    print(json.dumps([tid, text, args]), file=out)
assert args[:5] == ["-a", "never", "exec", "-s", "workspace-write"]
assert "--json" in args
assert ("--no-subagents" in args) == ("resume" not in args)
assert args[-1] == "-"
emit(type="thread.started", thread_id=tid)
if text.endswith("HOLD"):
    (base / "waiting").touch()
    deadline = time.monotonic() + 20
    while not (base / "release").exists():
        if time.monotonic() > deadline:
            sys.exit(2)
        time.sleep(0.05)
if text.endswith("FAIL"):
    emit(type="turn.failed", error="offline failure")
    sys.exit(1)
Path("结果 result.txt").write_text("fixed" if "resume" in args else "ok", encoding="utf-8")
emit(type="item.completed", item={"type":"agent_message", "text":"已执行，供审核"})
if not text.endswith("TRUNCATE"):
    emit(type="turn.completed")
'''


class RelayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.project = self.base / "示例 project"
        scripts = self.project / ".agents" / "skills" / "codex-relay" / "scripts"
        scripts.mkdir(parents=True)
        self.script = scripts / "relay.py"
        self.env = {k: os.environ[k] for k in ("PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC")
                    if k in os.environ}
        self.env.update(dict.fromkeys(("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
                                      "TMP", "TEMP", "TMPDIR", "CODEX_HOME"), str(self.base)))
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(self.base / ".gitconfig"),
                        LANG="en_US.UTF-8")

        # Override discovery only inside this test's temporary project.
        stub = self.base / "模拟 Codex.py"
        stub.write_text(STUB, encoding="utf-8")
        shutil.copyfile(SCRIPTS / "relay.py", self.script)
        shutil.copyfile(SCRIPTS / "selection.py", scripts / "selection.py")
        runtime = scripts / "runtime_support.py"
        shutil.copyfile(SCRIPTS / runtime.name, runtime)
        with runtime.open("a", encoding="utf-8") as out:
            out.write("\n\ndef codex_command():\n    import sys\n"
                      f"    return [sys.executable, {str(stub)!r}]\n")
        # Never dispatch a task unless both discovery calls reached the stub.
        self.relay("check")
        self.assertEqual((self.base / "checks").read_text(encoding="utf-8").splitlines(),
                         ["--version", "login status"])

    def invoke(self, *args, text="", ok=True):
        proc = subprocess.run(args, cwd=self.project, env=self.env, input=text.encode("utf-8"),
                              capture_output=True, timeout=30)
        self.assertEqual(proc.returncode == 0, ok, (proc.stdout, proc.stderr))
        return proc.stdout.decode("utf-8")

    def relay(self, *args, **kwargs):
        return self.invoke(sys.executable, "-I", self.script, *args, **kwargs)

    def calls(self):
        return [json.loads(line) for line in (self.base / "calls").read_text(encoding="utf-8").splitlines()]

    def exercise(self, git):
        self.relay("start", "alpha", text="需求甲 $HOME %PATH%\n保留空格和引号 '中文'")
        self.relay("start", "beta", text="需求乙")
        self.relay("review", "alpha", text="意见甲")
        self.relay("fix", "alpha", text="只改甲")
        self.assertEqual(self.relay("list").splitlines(), ["alpha", "beta"])
        self.assertNotIn("意见甲", self.relay("show", "beta"))
        a, b, c = self.calls()
        self.assertNotEqual(a[0], b[0])
        self.assertEqual(a[0], c[0])
        self.assertIn("resume", c[2])
        self.assertIn("需求甲 $HOME %PATH%\n保留空格和引号 '中文'", a[1])
        self.assertIn("意见甲", c[1])
        self.assertIn("只改甲", c[1])
        self.assertNotIn("需求乙", c[1])
        for call in (a, b, c):
            self.assertEqual("--skip-git-repo-check" in call[2], not git)
            self.assertEqual("--no-subagents" in call[2], "resume" not in call[2])
            for flag in ("--model", "--effort", "--service-tier"):
                self.assertNotIn(flag, call[2])
        record = json.loads(self.relay("show", "alpha"))
        self.assertEqual(record["thread"], a[0])
        first, review, last = record["events"]
        self.assertEqual(review["role"], "审核")
        self.assertEqual(last["report"], "已执行，供审核")
        self.assertIn("结果 result.txt", first["after"])
        if not git:
            self.assertIn("新增", first["after"])
            self.assertIn("可能修改", last["after"])
            self.assertFalse((self.project / ".git").exists())

    def test_plain_folder(self):
        self.exercise(git=False)

    def test_preferences_preview(self):
        catalog = self.relay("models")
        self.assertIn("gpt-6.3-astra", catalog)
        self.assertIn("gpt-example", catalog)
        preview = self.relay("preview", "--prefer", "GPT-6.3 Astra，推理强度极致，开启 Fast")
        self.assertIn("gpt-6.3-astra", preview)
        self.assertIn("ultra", preview)
        self.assertIn("开启", preview)
        self.relay("preview", "--prefer", "开启 Fast，关闭 Fast", ok=False)
        self.assertFalse((self.base / "calls").exists())
        self.assertFalse((self.project / ".codex-relay-local").exists())

    def test_fast_selection(self):
        for fast, tier in (("on", "fast"), ("off", "default")):
            task = "speed-" + fast
            self.relay("start", task, "--model", "GPT-6.3 Astra", "--effort", "ultra",
                       "--fast", fast, text="指定模型、强度和速度")
            event = json.loads(self.relay("show", task))["events"][0]
            self.assertEqual(event["selection"], {"model": "gpt-6.3-astra", "effort": "ultra",
                                                  "fast": fast})
            argv = self.calls()[-1][2]
            for flag, value in (("--model", "gpt-6.3-astra"), ("--effort", "ultra"),
                                ("--service-tier", tier)):
                self.assertEqual(argv.count(flag), 1)
                self.assertEqual(argv[argv.index(flag) + 1], value)

    def test_model_selection_and_resume(self):
        self.relay("start", "custom", "--model", "GPT-6.3 Astra", "--effort", "ultra",
                   text="选用指定模型")
        self.relay("review", "custom", text="继续修正")
        self.relay("fix", "custom", text="继承选择")
        self.relay("fix", "custom", "--effort", "high", text="保留模型")
        self.relay("start", "plain", text="不继承其他任务")
        calls = self.calls()
        self.assertEqual(len(calls), 4)
        records = json.loads(self.relay("show", "custom"))["events"]
        steps = [row for row in records if row["role"] == "执行"]
        self.assertEqual(len(steps), 3)
        for i, effort in enumerate(("ultra", "ultra", "high")):
            expected = {"model": "gpt-6.3-astra", "effort": effort}
            self.assertEqual(steps[i]["selection"], expected)
            tid, _, argv = calls[i]
            self.assertEqual(tid, calls[0][0])
            self.assertEqual("resume" in argv, i > 0)
            self.assertEqual("--no-subagents" in argv, i == 0)
            self.assertNotIn("--service-tier", argv)
            for flag in ("--model", "--effort"):
                self.assertEqual(argv.count(flag), 1)
                self.assertEqual(argv[argv.index(flag) + 1], expected[flag[2:]])
        self.assertNotEqual(calls[-1][0], calls[0][0])
        self.assertEqual(calls[-1][2], ["-a", "never", "exec", "-s", "workspace-write",
                                       "--no-subagents", "--json", "--skip-git-repo-check", "-"])
        plain = json.loads(self.relay("show", "plain"))["events"][0]
        self.assertEqual(plain.get("selection", {}), {})

    def test_model_only_and_invalid_overrides(self):
        self.relay("start", "model-only", "--model", "gpt-example", text="只指定模型")
        event = json.loads(self.relay("show", "model-only"))["events"][0]
        self.assertEqual(event["selection"], {"model": "gpt-example"})
        argv = self.calls()[0][2]
        self.assertEqual(argv[argv.index("--model") + 1], "gpt-example")
        self.assertNotIn("--effort", argv)
        self.relay("start", "unknown", "--model", "gpt-unknown", text="未知模型", ok=False)
        self.relay("start", "bad-level", "--model", "gpt-example", "--effort", "ultra",
                   text="模型不支持该强度", ok=False)
        self.relay("start", "bad-speed", "--model", "gpt-example", "--fast", "on",
                   text="模型不支持加速", ok=False)
        self.relay("fix", "model-only", "--fast", "on", text="不能给继承的模型开启加速", ok=False)
        self.assertEqual(len(self.calls()), 1)

    @unittest.skipUnless(shutil.which("git"), "Git unavailable")
    def test_git_folder(self):
        self.invoke("git", "init", "-q")
        self.exercise(git=True)
        self.assertNotIn("alpha.json", self.invoke("git", "status", "--porcelain", "-uall"))

    def test_input_file(self):
        source = self.project / "交接 说明.txt"
        self.relay("start", "missing-file", "--input-file", source, ok=False)
        for task, codec in (("utf8", "utf-8"), ("bom", "utf-8-sig")):
            source.write_bytes("第一行\r\n第二行".encode(codec))
            self.relay("start", task, "--input-file", source)
            record = json.loads(self.relay("show", task))
            self.assertEqual(record["events"][0]["text"].splitlines(), ["第一行", "第二行"])
            self.assertNotIn("\ufeff", self.calls()[-1][1])
        source.write_text("请修正", encoding="utf-8-sig")
        self.relay("review", "bom", "--input-file", source)
        source.write_text("再次核查", encoding="utf-8-sig")
        self.relay("fix", "bom", "--input-file", source)
        _, before, after = self.calls()
        self.assertEqual(before[0], after[0])
        self.assertIn("请修正", after[1])
        self.assertIn("再次核查", after[1])

    def test_project_lock(self):
        # Hold the real relay lock across two processes, on either operating system.
        with ThreadPoolExecutor(max_workers=1) as pool:
            active = pool.submit(self.relay, "start", "first", text="HOLD")
            try:
                deadline = time.monotonic() + 10
                while not (self.base / "waiting").exists():
                    self.assertFalse(active.done(), "mock quit before lock check")
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.05)
                self.relay("start", "second", text="blocked", ok=False)
                self.assertEqual(len(self.calls()), 1)
            finally:
                (self.base / "release").touch()
            active.result()
        self.relay("start", "second", text="now free")
        self.assertEqual(len(self.calls()), 2)

    def test_rejection_and_failure(self):
        self.relay("start", "../invalid", text="x", ok=False)
        self.relay("start", "empty", ok=False)
        self.relay("fix", "missing", text="x", ok=False)
        for name in ("con", "aux", "lpt1"):
            self.relay("start", name, text="x", ok=False)
        self.assertFalse((self.base / "calls").exists())
        for task in ("fail", "truncate"):
            self.relay("start", task, text=task.upper(), ok=False)
            previous = self.relay("show", task)
            self.assertEqual(json.loads(previous)["events"][-1]["state"], "未完成")
            self.relay("start", task, text="duplicate", ok=False)
            self.assertEqual(previous, self.relay("show", task))


if __name__ == "__main__":
    unittest.main(verbosity=2)
