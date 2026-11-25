"""Salvage exact spans from syntactically complete but rejected extraction drafts.

Does not fix wording or accept unverifiable text; missing parts remain review items.
The failed output is retained separately and cannot count as approved evidence.
"""
import json,hashlib
from pathlib import Path
catalog=json.loads(Path('seed/catalog.json').read_text(encoding='utf8'))
for route in catalog['routes']:
 for start in range(0,len(route['facts']),6):
    path=Path('private/fact-extraction')/(route['id']+'-'+str(start)+'.json')
    failed=path.with_name(path.stem+'-failure.json')
    if path.exists() or not failed.exists():continue
    response=json.loads(failed.read_text(encoding='utf8'))['response'].strip()
    if response.startswith('```'):response=response.split('\n',1)[1].rsplit('```',1)[0]
    try:data=json.loads(response)
    except ValueError:continue
    chunk=route['facts'][start:start+6];sources={f['id']:f['text'] for f in chunk}
    facts=[];reviews=[x for x in data.get('needs_review',[]) if x.get('source_id') in sources]
    for item in data.get('facts',[]):
        sid=item.get('source_id');quotes=item.get('quotes',[])
        if sid not in sources:continue
        verified=[q for q in quotes if isinstance(q,str) and q.strip() and q in sources[sid]]
        if verified:facts.append({'source_id':sid,'quotes':verified})
        if len(verified)!=len(quotes):reviews.append({'source_id':sid,'reason':'Rejected non-exact model excerpts. Check original before relying on the remaining subset.'})
    covered={x['source_id'] for x in facts+reviews}
    reviews.extend({'source_id':sid,'reason':'No verified product excerpt; source remains archived for review'} for sid in sources if sid not in covered)
    path.write_text(json.dumps({'source_digest':hashlib.sha256(json.dumps(chunk,ensure_ascii=False,sort_keys=True).encode()).hexdigest(),
        'business_approved':False,'filtered_from_failed_attempt':failed.name,'result':{'facts':facts,'needs_review':reviews}},ensure_ascii=False,indent=2),encoding='utf8')
    print(path.name,'retained only exact spans; review required')
