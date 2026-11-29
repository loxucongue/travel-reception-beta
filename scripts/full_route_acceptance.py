"""Frozen all-route comparison, resumable, common judge and no channel send capability."""
import asyncio,json,os,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.rehearsal_environment import environment
from beta.db import Record,Job,put,public
from beta.config import seed_config,compile_release
from beta.evaluation import evaluate
from sqlalchemy import select

async def main():
    sessions=environment()
    if os.getenv('BETA_HELD_OUT_FIRST')=='1':
        import beta.route_scenarios as case_module
        original=case_module.scenarios
        case_module.scenarios=lambda snapshot:sorted(original(snapshot),key=lambda c:not c.get('held_out'))
    catalog=json.loads(Path('seed/catalog-separated.json').read_text(encoding='utf8'))
    extraction=json.loads(Path('private/fact-extraction-report.json').read_text(encoding='utf8'))
    if extraction['unextracted']:raise RuntimeError('Finish missing extraction batches before all-route acceptance')
    profiles=json.loads(os.environ['MODEL_PROFILES'])
    profiles['common_judge']={**profiles['flash'],'thinking':'disabled'}
    for model in ('flash','pro'):profiles[model].update(thinking='enabled',reasoning_effort='low')
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    out=Path('output/all-route-acceptance');out.mkdir(parents=True,exist_ok=True)
    for model in sys.argv[1:] or ['flash','pro']:
        cfg=seed_config();cfg.update(name='All-route separated evidence '+model,provider=model,
            destinations=sorted({d for r in catalog['routes'] for d in r['destinations']}),
            route_ids=['route-'+r['id'] for r in catalog['routes']])
        cfg['policy'].update(max_rounds=8,timeout_seconds=180,max_output_tokens=4096)
        cfg['tools']=[t for t in cfg['tools'] if t not in ('remember_need','quote','plan_itinerary')]
        routes=[{'id':'route-'+r['id'],'data':r} for r in catalog['routes']]
        required={m for r in catalog['routes'] for m in r['material_ids']}
        materials=json.loads(Path('seed/materials.json').read_text(encoding='utf8'))
        snapshot=compile_release(cfg,[],routes,offers=[{'id':'offer-'+o['id'],'data':o} for o in catalog['offers']],
            materials=[{'id':'material-'+m['id'],'data':m} for m in materials if m['id'] in required],trial=True)
        repeats=int(os.getenv('BETA_CRITICAL_REPEATS','3'))
        marker='all-route-final-'+snapshot['digest']+('' if repeats==3 else '-single')
        with sessions() as db:
            job=db.scalar(select(Job).where(Job.dedup_key==marker))
            if not job:
                release=put(db,'release',snapshot,owner='isolated-acceptance')
                job=Job(kind='evaluation',dedup_key=marker,owner=release.id,status='running',
                    payload={'release_id':release.id,'judge_provider':'common_judge','critical_repeats':repeats})
                db.add(job);db.commit()
            jid=job.id;complete=job.status=='completed'
            if job.status=='paused':job.status='running';db.commit()
        print(model,'job',jid,'resumed' if complete else 'running',flush=True)
        if not complete:
            async def protect_budget():
                while True:
                    await asyncio.sleep(15)
                    with sessions() as db:
                        budget=db.get(Record,'model-budget').payload
                        job=db.get(Job,jid)
                        if job.status!='running':return
                        if budget['limit_cny']-budget['reserved_cny']<0.75:
                            job.status='paused';job.payload={**job.payload,'pause_reason':'budget buffer; finish current case, preserve remaining coverage as incomplete'};db.commit();return
            monitor=asyncio.create_task(protect_budget())
            try:await evaluate(sessions,jid)
            finally:
                monitor.cancel()
                try:await monitor
                except asyncio.CancelledError:pass
        with sessions() as db:
            job=db.get(Job,jid)
            if job.status!='completed':
                print(model,job.status,'saved partial cases; no complete result',flush=True)
                return
            result=db.get(Record,job.result['evaluation_id'])
            (out/(model+'.json')).write_text(json.dumps(public(result),ensure_ascii=False,indent=2),encoding='utf8')
            print(model,'completed',result.payload['acceptance_rate'],'critical',result.payload['critical_failures'],flush=True)

if __name__=='__main__':asyncio.run(main())
