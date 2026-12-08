import copy,json,shutil
from pathlib import Path
from scripts.quality_methods_20261208 import IDENTITY,CONSULTATION,CONTACT,PLANNING

ROOT=Path(__file__).resolve().parents[1]
source=ROOT/'private/quality-review-20261208'
out=ROOT/'private/quality-cycle-20261208'
out.mkdir(exist_ok=True)
cfg=json.loads((source/'configuration.json').read_text('utf8'))
cfg['name']='回答质量候选A · 2026-12-08'
cfg['identity']=IDENTITY
for key,value in [('consultation',CONSULTATION),('contact',CONTACT),('planning',PLANNING)]:cfg['skills'][key]['instructions']=value
for m in cfg['modes'].values():m['response_style']='Natural chat in the guest language. Give the useful answer and necessary condition; avoid repeating the whole plan or asking questions already answered. A brief acknowledgement can be complete.'
(out/'configuration.json').write_text(json.dumps(cfg,ensure_ascii=False,indent=2),'utf8')
shutil.copy2(source/'catalog.json',out/'catalog.json')
print(out)
