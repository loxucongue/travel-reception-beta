"""Build local design data from the imported business snapshot, never a live API."""
import json
from pathlib import Path
root=Path(__file__).resolve().parents[2]
out=Path(__file__).parent
p=json.loads((root/'private/business-html-20261206/catalog.json').read_text(encoding='utf8'))
sources=json.loads((root/'private/business-html-20261206/extracted.json').read_text(encoding='utf8'))
cfg=json.loads((root/'private/business-html-20261206/configuration.json').read_text(encoding='utf8'))
data={**p,'sources':sources['sources'],'modes':cfg['modes'],'skills':cfg['skills'],'snapshot':'2026-12-06'}
(out/'data.js').write_text('window.DATA='+json.dumps(data,ensure_ascii=False).replace('</','<\\/')+';',encoding='utf8')
print(len(p['entities']),len(p['materials']))
