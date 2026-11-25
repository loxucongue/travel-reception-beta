"""Compile source-exact extraction into a trial catalogue, never a reviewed one."""
import json,hashlib,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from beta.domain import Route

catalog=json.loads(Path('seed/catalog.json').read_text(encoding='utf8'))
report={'routes':[],'unextracted':[],'review_required':[]}
for route in catalog['routes']:
    facts=route['facts'];count=0
    for start in range(0,len(facts),6):
        chunk=facts[start:start+6]
        digest=hashlib.sha256(json.dumps(chunk,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        path=Path('private/fact-extraction')/(route['id']+'-'+str(start)+'.json')
        extracted={}
        if path.exists():
            data=json.loads(path.read_text(encoding='utf8'))
            if data['source_digest']!=digest:raise ValueError('Source changed: '+str(path))
            extracted={f['source_id']:f['quotes'] for f in data['result']['facts']}
            report['review_required'].extend({'route_id':route['id'],**x} for x in data['result']['needs_review'])
        else:report['unextracted'].extend(f['id'] for f in chunk)
        for fact in chunk:
            fact['product_quotes']=extracted.get(fact['id'],[])
            fact['separation_status']='candidate'
            if fact['product_quotes']:
                fact['status']='imported';count+=1
    route['unresolved'].append({'kind':'product_excerpt_review','action':'Review extracted product spans and skipped policies against original source'})
    Route.model_validate(route)
    report['routes'].append({'route_id':route['id'],'with_excerpts':count,'total':len(facts)})
Path('seed/catalog-separated.json').write_text(json.dumps(catalog,ensure_ascii=False,indent=2),encoding='utf8')
Path('private/fact-extraction-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps({'unextracted':len(report['unextracted']),'routes':report['routes']}))
