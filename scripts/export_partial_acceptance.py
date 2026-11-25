"""Read-only receipt for paused runs; never masquerades as completed evaluation."""
import json,sqlite3
from pathlib import Path
d=sqlite3.connect('file:private/real-acceptance.db?mode=ro',uri=True)
for model,jid in [('flash','05dec5f9749e472e917c607860c8aed7'),('pro','f9e5df35a79b45c1b17f387620dbe92e')]:
 status,payload,result=d.execute('select status,payload,result from jobs where id=?',(jid,)).fetchone()
 if status=='completed':continue
 cases=[json.loads(x[0]) for x in d.execute('select payload from records where kind=? and owner=? order by created_at',('evaluation_case',jid))]
 repeats=json.loads(payload).get('critical_repeats',3)
 data={'cases':cases,'status':status,'complete_suite':False,'independent_scenarios':40,'critical_repeats':repeats,
       'expected_run_count':100 if repeats==3 else 40,'completed_run_count':len(cases),
       'acceptance_rate':sum(bool(c.get('model_assessment') and c['model_assessment']['acceptable'] and not c['failure']) for c in cases)/max(len(cases),1),
       'critical_failures':sum(bool(c['failure'] or c.get('model_assessment') and c['model_assessment']['critical_failure']) for c in cases),
       'eligible':False,'business_review':'pending','model_assessment_only':True}
 out=Path('output/all-route-acceptance');out.mkdir(parents=True,exist_ok=True)
 (out/(model+'-partial.json')).write_text(json.dumps({'id':jid,'kind':'incomplete_evaluation_receipt','data':data},ensure_ascii=False,indent=2),encoding='utf8')
 print(model,status,len(cases),'cases saved, not complete')
