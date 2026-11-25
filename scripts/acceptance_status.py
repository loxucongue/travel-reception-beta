import json,sqlite3
db=sqlite3.connect('private/real-acceptance.db')
print('jobs',list(db.execute('select kind,status,count(*) from jobs group by kind,status')))
budget=json.loads(db.execute('select payload from records where id=?',('model-budget',)).fetchone()[0])
print('budget',budget)
cases=[json.loads(row[0]) for row in db.execute('select payload from records where kind=? order by created_at',('evaluation_case',))]
print('cases',len(cases),'failures',sum(bool(c['failure'] or (c['model_assessment'] or {}).get('critical_failure')) for c in cases))
for c in cases[-3:]:
 print(json.dumps({k:c[k] for k in ('case_id','repeat','failure','model_assessment')},ensure_ascii=False))
