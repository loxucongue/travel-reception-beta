"""Read-only deployment inventory. Output is private because nginx may contain tokens."""
import json
from pathlib import Path
import subprocess


def cmd(args):
    r = subprocess.run(args, capture_output=True, text=True)
    return {"code": r.returncode, "stdout": r.stdout, "stderr": r.stderr}


ids = subprocess.check_output(["docker", "ps", "-aq"], text=True).split()
containers = json.loads(subprocess.check_output(["docker", "inspect", *ids], text=True))
out = {"hostname": cmd(["hostname"]), "nginx": cmd(["nginx", "-T"]),
       "containers": [{k: c[k] for k in ("Id", "Name", "Image", "State", "Mounts", "NetworkSettings")} | {
           "config": {k: c["Config"].get(k) for k in ("Image", "Labels", "Cmd", "WorkingDir")}} for c in containers],
       "listeners": cmd(["ss", "-lntp"]), "memory": cmd(["free", "-m"]), "disk": cmd(["df", "-h", "/"]),
       "integration": cmd(["systemctl", "cat", "chatwoot-test-integration.service"]),
       "services": cmd(["systemctl", "list-units", "--type=service", "--state=running", "--no-pager"]),
       "integration_files": [str(p) for p in Path("/opt/chatwoot-test").rglob("*") if p.is_file() and not any(s in p.parts for s in ("venv", ".venv", "node_modules", ".git", "__pycache__"))][:100]}
print(json.dumps(out, ensure_ascii=False))
