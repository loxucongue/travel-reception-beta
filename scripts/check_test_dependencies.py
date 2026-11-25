import json
from pathlib import Path
import subprocess

matches = []
roots = [Path('/etc/systemd/system'), Path('/etc/nginx'), Path('/opt/rujing2-ai/current'), Path('/opt/travelgu')]
needles = [b'13000', b'18012', b'chatwoot-test', b'__chatwoot_test']
for root in roots:
    if not root.exists():
        continue
    for p in root.rglob('*'):
        if not p.is_file() or any(x in p.parts for x in ('.git', 'node_modules', 'venv', '.venv', '__pycache__', 'dist')):
            continue
        try:
            if p.stat().st_size > 1_000_000:
                continue
            content = p.read_bytes()
        except OSError:
            continue
        found = [n.decode() for n in needles if n in content]
        if found:
            matches.append({'path': str(p), 'references': found})
print(json.dumps({'references': matches, 'compose': Path('/opt/chatwoot-test/compose.yaml').read_text(),
    'containers_stats': subprocess.check_output(['docker','stats','--no-stream','--format','{{.Name}} {{.MemUsage}}'],text=True)}))
