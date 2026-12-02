"""Budgeted full customer-sequence calibration, never a full-population acceptance claim."""
import asyncio,json,sys,os,argparse
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.rehearsal_environment import environment
from scripts.development_catalog import development_catalog
from beta.catalog_release import default_configuration,compile_catalog_release
from beta.db import Record,Job,put,uid
import beta.evaluation as evaluation
from beta.business_clock import frozen_business_time

async def main():
 parser=argparse.ArgumentParser()
 parser.add_argument('--conversation',type=int,default=1270)
 parser.add_argument('--candidate',action='store_true')
 parser.add_argument('--thinking',choices=['high','disabled'],default='high')
 parser.add_argument('--provider',choices=['flash','pro'],default='flash')
 parser.add_argument('--current-catalog',action='store_true')
 args=parser.parse_args()
 if args.conversation not in (1270,1248):
  raise ValueError('Case requires privacy and semantic replay review before paid execution')
 root=Path('private/lifecycle-20261202');source=json.loads((root/'replay-candidates-private.json').read_text(encoding='utf8'))
 case=next(c for c in source['cases'] if c['source_conversation_id']==args.conversation)
 # Reviewed case contains no contact IDs/names. Keep all seven actual customer turns.
 times=[];pending=None
 for e in case['timeline']:
  if e['private']:continue
  if e['direction']=='incoming' and e['text'].strip():pending=e['timestamp']
  elif e['direction']!='incoming' and pending:times.append(pending);pending=None
 if pending:times.append(pending)
 assert len(times)==len(case['turns'])
 sessions=environment();profiles=json.loads(os.environ['MODEL_PROFILES'])
 ceiling=json.loads(Path('private/lifecycle-budget.json').read_text())['task_stop_at_reserved_cny']
 for p in profiles.values():p['cumulative_task_ceiling_cny']=ceiling
 profiles['judge']={**profiles['flash'],'thinking':'disabled'}
 profiles[args.provider]['thinking']='enabled' if args.thinking=='high' else 'disabled'
 if args.thinking=='high':profiles[args.provider]['reasoning_effort']='high'
 os.environ['MODEL_PROFILES']=json.dumps(profiles)
 if args.current_catalog:
  from scripts.lifecycle_catalog import lifecycle_catalog
  graph,manifest=lifecycle_catalog()
 else:graph,manifest=development_catalog()
 cfg=default_configuration('lifecycle-calibration');cfg['provider']=args.provider
 if args.candidate:
  cfg['identity']+=' Work like a concise sales advisor: answer the current concern, then help with one useful next decision. Use reference examples as examples, not selected dates or confirmed arrangements. Keep catalogue facts, computed amounts and unverified availability distinct. When a guest is comparing or discussing with others, offer genuinely useful continued advisor contact if appropriate, without waiting for every trip detail.'
  cfg['skills']['consultation']['instructions']='Resolve the current question using the smallest relevant set of product evidence. Reuse supplied needs; avoid re-listing the whole itinerary or all fee terms when only one issue is being discussed. Distinguish what the record supports from what still needs a supplier check: eligibility for a group is not confirmed operation, and route duration alone does not establish included nights. After useful answers, consider a light contact invitation linked to the guest actual next task, while respecting prior invitations, refusals and service mode. A polite acknowledgement need not trigger another summary or questionnaire.'
 snapshot=compile_catalog_release(cfg,graph.model_dump(mode='json'),trial=True)
 suite=[{**case,'mode':'sales','language':'zh','held_out':False,'critical':False,'fixture':{},
 'rubric':'Evaluate the entire customer lifecycle: answer current questions from evidence, preserve corrections and avoid repetitive questionnaires; considering is not refusal; offer useful optional contact naturally in sales mode without withholding answers. Respect refusal and cancellation. Do not invent prices, benefits, driving time or confirmed departures. Elapsed date difference differs from inclusive itinerary days. Historical customer replies may refer to the old assistant: clarify ambiguous references or correct unsupported premises instead of assuming unseen context. Judge actual generated dialogue and tools, not fixed phrases.',
 'replay_scope':'Historical customer sequence calibration; original assistant replies not supplied; historical timing replayed; no autonomous silence events in this batch. Ambiguous short replies and premises induced by old replies require separate semantic review; this is not an adaptive simulated customer.'}]
 evaluation.load_suite=lambda:suite
 original=evaluation.reception;index=0
 async def timed(*args,**kwargs):
  nonlocal index
  clock=times[index];index+=1
  with frozen_business_time(clock):await original(*args,**kwargs)
 evaluation.reception=timed
 with sessions() as db:
  release=put(db,'release',snapshot,owner='lifecycle-calibration')
  job=Job(kind='evaluation',status='running',dedup_key=uid(),owner=release.id,payload={'release_id':release.id,'critical_repeats':1,'business_time':times[0],'judge_provider':'judge'})
  db.add(job);db.commit();jid=job.id
 (root/('run-'+jid+'.json')).write_text(json.dumps({'job_id':jid,'release_id':release.id,'case_id':case['id'],'source_conversation_id':args.conversation,'turn_count':len(case['turns']),'source_times':times,'thinking':args.thinking,'candidate':args.candidate,'provider':args.provider,'catalog_manifest':manifest},ensure_ascii=False,indent=2),encoding='utf8')
 print(json.dumps({'job_id':jid,'turns':len(case['turns'])}),flush=True)
 await evaluation.evaluate(sessions,jid)
 with sessions() as db:
  job=db.get(Job,jid);print(json.dumps({'status':job.status,'error':job.error,'result':job.result}),flush=True)
if __name__=='__main__':asyncio.run(main())
