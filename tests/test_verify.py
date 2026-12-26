"""Offline verification with a synthetic stdio app server, including Windows."""
from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("verify", ROOT / "verify.py")
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)

SERVER = r"""
import json, sys, time
assert sys.argv[3:] == ["app-server", "--stdio"]
if sys.argv[2] == "hang":
    time.sleep(30)
elif sys.argv[2] == "exit":
    sys.exit(0)
for line in sys.stdin:
    req = json.loads(line)
    method = req["method"]
    if method == "initialized":
        continue
    if method == "initialize":
        assert req["params"]["clientInfo"]["version"] == "1.2.0"
        data = {}
    elif method == "thread/read":
        data = {"thread": {"id": req["params"]["threadId"], "cwd": sys.argv[1]}}
        if sys.argv[2] == "snapshot":
            data["thread"].update(model="current-model", reasoningEffort="high", serviceTier="priority")
        elif sys.argv[2] == "partial":
            data["thread"].update(model="current-model", reasoningEffort=None, serviceTier=None)
    elif method == "thread/turns/list":
        assert req["params"]["limit"] == 10
        assert req["params"]["itemsView"] == "full"
        data = {"data": [{"status":"completed", "items":[
            {"type":"userMessage", "content":[{"type":"text","text":"<stdin>\n交接\n本次任务\n检查目录\n</stdin>"}]},
            {"type":"commandExecution", "status":"completed", "exitCode":0},
            {"type":"commandExecution", "status":"failed", "exitCode":1},
            {"type":"agentMessage", "phase":"final_answer", "text":"目录\r\n已检查"},
        ]}]}
        if sys.argv[2] == "snapshot":
            data["data"].insert(0, {"status":"inProgress", "items":[]})
    else:
        raise ValueError("unapproved method")
    print(json.dumps({"method":"notification"}), flush=True)
    print(json.dumps({"id":req["id"],"result":data}), flush=True)
"""


class VerifyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name).resolve() / "核验 example"
        self.folder = self.project / ".codex-relay-local"
        self.folder.mkdir(parents=True)
        self.server = self.project.parent / "测试 server.py"
        self.server.write_text(SERVER, encoding="utf-8")
        self.task = self.folder / "demo.json"
        self.events = [{"role":"执行", "text":"检查目录", "state":"返回报告，待审核", "report":"目录\n已检查"},
                       {"role":"审核", "text":"已复核"}]
        self.record = {"thread":str(uuid4()), "events":self.events}
        self.save()
        self.argv = [sys.executable, "-I", "-X", "utf8", str(self.server), str(self.project), "normal"]
        stub = patch.object(verify, "codex_command", return_value=self.argv)
        self.addCleanup(stub.stop)
        self.command = stub.start()

    def save(self):
        self.task.write_text(json.dumps(self.record, ensure_ascii=False), encoding="utf-8")

    def test_read_only_match(self):
        before = self.task.read_bytes()
        ok, message = verify.verify(self.project, "demo")
        self.assertTrue(ok, message)
        self.assertIn("成功 1 条，失败 1 条", message)
        self.assertIn("已记录审核意见", message)
        self.assertIn("无法确认审核模型", message)
        self.assertIn("未记录请求参数", message)
        self.assertIn("服务层 未返回", message)
        self.assertNotIn("Fast 请求关闭", message)
        self.assertEqual(self.task.read_bytes(), before)
        self.events.append(dict(self.events[0]))
        self.save()
        self.assertIn("还没有保存审核意见", verify.verify(self.project)[1])

    def test_selection_history_separate_from_thread_snapshot(self):
        self.argv[-1] = "snapshot"
        self.events[0]["selection"] = {"model":"first-model", "effort":"low", "fast":"off"}
        self.events.append(dict(self.events[0], selection={"model":"second-model", "effort":"ultra", "fast":"on"}))
        self.save()
        ok, message = verify.verify(self.project)
        self.assertTrue(ok, message)
        self.assertIn("第 1 轮  模型 first-model · 推理强度 low · Fast 请求关闭", message)
        self.assertIn("本轮  模型 second-model · 推理强度 ultra · Fast 请求开启", message)
        self.assertIn("会话当前配置（Codex 返回）  模型 current-model · 推理强度 high · 服务层 priority", message)
        self.assertIn("匹配的是历史轮次", message)
        self.assertIn("无法确认本轮 Fast 是否生效或实际计费档位", message)

    def test_omitted_settings_and_unknown_service_tier(self):
        self.argv[-1] = "partial"
        self.events[0]["selection"] = {}
        self.events.append(dict(self.events[0], selection={"fast":"on"}))
        self.save()
        ok, message = verify.verify(self.project)
        self.assertTrue(ok, message)
        self.assertIn("第 1 轮  模型 未指定 · 推理强度 未指定 · Fast 未指定", message)
        self.assertIn("本轮  模型 未指定 · 推理强度 未指定 · Fast 请求开启", message)
        self.assertIn("由 Codex CLI 或原会话决定", message)
        self.assertIn("模型 current-model · 推理强度 未返回 · 服务层 未返回", message)
        self.assertNotIn("历史轮次", message)
        self.assertNotIn("Fast 请求关闭", message)

    def test_rejects_mismatches(self):
        for delta in ({"text":"目录"}, {"report":"另一个回答"}, {"state":"未完成"}):
            self.events.append(dict(self.events[0], **delta))
            self.save()
            self.assertFalse(verify.verify(self.project)[0])
        self.events.append(dict(self.events[0]))
        self.save()
        self.argv[-2] = str(self.project.parent)
        self.assertIn("项目目录不符", verify.verify(self.project)[1])

    def test_headless(self):
        (self.folder / "second.json").write_bytes(self.task.read_bytes())
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(verify.main(["--project", str(self.project)]), 1)
            self.assertIn("--task", out.getvalue())
            self.assertEqual(verify.main(["--project", str(self.project), "--task", "../demo"]), 1)
            self.command.assert_not_called()
            self.assertEqual(verify.main(["--project", str(self.project), "--task", "demo"]), 0)

    def test_timeout_or_eof(self):
        for mode, error in (("hang", TimeoutError), ("exit", RuntimeError)):
            self.argv[-1] = mode
            with self.assertRaises(error):
                with verify.client(timeout=0.3 if mode == "hang" else 10):
                    self.fail("mock server never initialized")

    def test_nonexistent_task_launcher(self):
        self.task.unlink()
        cmd = ([str(ROOT / "verify-windows.cmd")] if sys.platform == "win32"
               else ["/bin/bash", str(ROOT / "核验Codex调用.command")])
        result = sp.run(cmd + ["--project", str(self.project), "--task", "demo"],
                        cwd=self.project.parent, capture_output=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("暂无交接任务", result.stdout)


if __name__ == "__main__":
    unittest.main()
