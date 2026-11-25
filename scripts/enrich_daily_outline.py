"""Parse explicitly numbered product days; never infer nightly hotels from stops."""
import json,re,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from beta.domain import Route
path=Path('seed/catalog-separated.json')
catalog=json.loads(path.read_text(encoding='utf8'))
for route in catalog['routes']:
    days=[]
    for fact in route['facts']:
        if not fact['id'].endswith(('.days','.itinerary')):continue
        # Explicit D1/D2 headings are structural source syntax, not intent rules.
        matches=list(re.finditer(r'(?<![A-Za-z0-9])D(\d{1,2})(?!\d)',fact['text']))
        if not matches:continue
        for i,m in enumerate(matches):
            text=fact['text'][m.end():matches[i+1].start() if i+1<len(matches) else len(fact['text'])].strip('；;。 \n')
            days.append({'day':int(m.group(1)),'activities':text,'evidence':[{**fact['evidence'][0],'quote':text}]})
    route['itinerary_days']=days;route['itinerary_status']='imported' if days else 'unknown'
    normalized=Route.model_validate(route).model_dump(mode='json')
    route.update(normalized)
path.write_text(json.dumps(catalog,ensure_ascii=False,indent=2),encoding='utf8')
print('Explicit daily outlines',sum(bool(r['itinerary_days']) for r in catalog['routes']))
