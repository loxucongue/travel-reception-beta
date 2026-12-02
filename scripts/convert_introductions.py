"""Convert initial delivery packages from a verified snapshot into reviewable v2 data."""
import json,hashlib,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from beta.catalog import Catalog

def convert(base,snapshot):
 data=Catalog.model_validate(base).model_dump(mode='json');entities={e['id']:e for e in data['entities']};materials={m['id']:m for m in data['materials']}
 report=[];packages=[]
 manifest=json.loads((snapshot/'manifest.json').read_text(encoding='utf8'))
 for entry in manifest['files']:
  if not entry['path'].startswith('1/') or not entry['path'].endswith('/route-package.json'):continue
  raw=(snapshot/'files'/entry['path']).read_bytes();assert hashlib.sha256(raw).hexdigest()==entry['sha256']
  source=json.loads(raw);rid=source['route_variant'];product=entities[rid];items=[]
  for key in source['content_sequence']:
   group=source['content_groups'][key]
   if not group.get('initial_delivery'):continue
   evidence={'source_id':entry['source'],'source_kind':'legacy_release','sha256':entry['sha256'],'pointer':'/content_groups/'+key}
   text=group.get('approved_text','');decision='原初始介绍原文，待测试审核'
   if group.get('seasonal_override'):
    text=group['seasonal_override'].get('undated_text','')
    decision='按未定日期表达保存季节差异，避免默认承诺绒布住宿'
   block=[]
   if text:
    fid=rid+'-intro-'+key
    product['facts'].append({'id':fid,'key':'introduction_'+key,'value':text,'audience':'customer','status':'imported','evidence':[evidence],'scope':{'product_ids':[rid]}})
    block.append({'id':key+'-text','kind':'fact','reference_id':fid})
   pictures=[];missing=[]
   for asset in group.get('asset_keys',[]):
    if asset not in materials or rid not in materials[asset]['entity_ids']:missing.append(asset);continue
    pictures.append({'id':key+'-'+asset,'kind':'material','reference_id':asset})
   items.extend(pictures+block if group.get('delivery_mode')=='assets_then_text' else block+pictures)
   report.append({'route_id':rid,'group':key,'decision':decision,'missing_assets':missing,'source':evidence})
  if items:packages.append({'id':rid+'-initial','product_id':rid,'version':entry['sha256'],'items':items,'status':'imported','evidence':[{'source_id':entry['source'],'source_kind':'legacy_release','sha256':entry['sha256']}]})
 data['introductions']=packages
 return Catalog.model_validate(data),report

if __name__=='__main__':
 snapshot=Path(sys.argv[1]);base=json.loads(Path('private/catalog-v2/legacy-converted.json').read_text(encoding='utf8'))
 catalog,report=convert(base,snapshot);out=Path('private/catalog-v2/production-20261202');out.mkdir(exist_ok=True)
 (out/'catalog.json').write_text(catalog.model_dump_json(indent=2),encoding='utf8')
 (out/'decisions.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
 print(json.dumps({'packages':len(catalog.introductions),'items':sum(len(p.items) for p in catalog.introductions),'missing_assets':sum(len(r['missing_assets']) for r in report),'status':'candidate_not_published'}))

