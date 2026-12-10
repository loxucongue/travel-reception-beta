"""Local operator helper. Credentials stay in existing private note, never output."""
import argparse
import json
import os
from pathlib import Path
import re

import paramiko


def connect():
    path=Path(os.environ.get('BETA_SSH_CREDENTIAL_NOTE',
        'F:/xwechat_files/wxid_k49ju869xcg322_7250/msg/file/2026-10/HuangJZ .md'))
    note=path.read_text(encoding='utf-8')
    passwords=re.findall(r'PW:\s*(\S+)',note)
    if '47.82.3.154' not in note or len(passwords)!=1:
        raise ValueError('Test host credential note must identify the expected host and exactly one PW field')
    c = paramiko.SSHClient()
    try:
        # Explicit trusted-key path permits workspace moves without disabling verification.
        c.load_host_keys(os.environ.get('BETA_SSH_KNOWN_HOSTS',
            "E:/ai_code/travel_ai_Chatwoot/output/deploy/rujing2/known_hosts"))
        c.set_missing_host_key_policy(paramiko.RejectPolicy())
        c.connect("47.82.3.154", username="root", password=passwords[0], look_for_keys=False, allow_agent=False,
                  timeout=20,banner_timeout=20,auth_timeout=20)
        _, out, _ = c.exec_command("hostname",timeout=20)
        if out.read().decode().strip() != "iZt4n5duosw1toc8qionxnZ":
            raise RuntimeError("Host fingerprint mismatch")
    except Exception:
        c.close()
        raise
    return c


def command(c, value, timeout=60):
    _, out, err = c.exec_command(value, timeout=timeout)
    output, error = out.read().decode(), err.read().decode()
    code = out.channel.recv_exit_status()
    if code:
        raise RuntimeError(f"Remote command failed ({code}): {error[:500]}")
    return output


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--script", required=True)
    p.add_argument("--output")
    args = p.parse_args()
    with connect() as c:
        source = Path(args.script).read_text(encoding="utf-8")
        stdin, out, err = c.exec_command("python3 -", timeout=180)
        stdin.write(source)
        stdin.channel.shutdown_write()
        value, errors = out.read().decode(), err.read().decode()
        if out.channel.recv_exit_status():
            raise RuntimeError(errors[:1000])
        if args.output:
            Path(args.output).parent.mkdir(parents=True, exist_ok=True)
            Path(args.output).write_text(value, encoding="utf-8")
            print("Saved private inventory:", args.output)
        else:
            print(value)


if __name__ == "__main__":
    main()
