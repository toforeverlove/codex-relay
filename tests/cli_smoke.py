"""Check actual CLI syntax and app-server initialization without starting a task."""
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from verify import client, codex_command

cmd = codex_command()
print("Selected Codex entry:", cmd[0], flush=True)
subprocess.run(cmd + ["--version"], check=True, timeout=30)
for options in (["--no-subagents", "--service-tier", "default"], ["resume"]):
    help_text = subprocess.check_output(
        cmd + ["-a", "never", "exec", "-s", "workspace-write", "--effort", "medium",
               "--json", *options, "--skip-git-repo-check", "--help"],
        timeout=30, encoding="utf-8")
    if "--skip-git-repo-check" not in help_text:
        raise RuntimeError("CLI does not support requested options")
with client() as rpc:
    print("app-server handshake OK")
