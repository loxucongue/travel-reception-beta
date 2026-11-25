"""Read-only local acceptance progress; no model calls or credentials."""
import json,sqlite3
from pathlib import Path
d=sqlite3.connect('file:private/real-acceptance.db?mode=ro',uri=True)
budget=json.loads(d.execute('select payload from records where id=?',('model-budget',)).fetchone()[0])
print(json.dumps({'local_limit_cny':budget['limit_cny'],'charged_and_reserved_upper_bound_cny':round(budget['reserved_cny'],4)}))
for p in Path('private').glob('all-routes-*.json'):
    data=json.loads(p.read_text(encoding='utf8'))
    print(p.name,'routes',len(data),'turns',sum(len(x['turns']) for x in data),'errors',sum(bool(x.get('error')) for x in data))
for p in Path('private/fact-extraction').glob('*failure*'):
    print(p.name,json.loads(p.read_text(encoding='utf8'))['error'])
print('extracted batches',len(list(Path('private/fact-extraction').glob('*.json'))))
