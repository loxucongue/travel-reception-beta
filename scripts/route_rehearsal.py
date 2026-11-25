"""All-route isolated multi-turn capture; quality is reviewed separately."""
import asyncio,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from real_acceptance import environment
from beta.config import compile_release,seed_config
from beta.db import Record,Job,put,uid
from beta.domain import Customer,TripNeeds
from beta.runtime import reception
from sqlalchemy import select

async def main():
    sessions=environment();catalog=json.loads(Path('seed/catalog.json').read_text(encoding='utf8'))
    model=sys.argv[1] if len(sys.argv)>1 else 'flash'
    output=Path('private/all-routes-'+model+'.json')
    results=json.loads(output.read_text(encoding='utf8')) if output.exists() else []
    complete={r['route_id'] for r in results if len(r['turns'])==3 and not r.get('error')}
    routes=[{'id':'route-'+r['id'],'data':r} for r in catalog['routes']]
    cfg=seed_config();cfg.update(name='All-route structural rehearsal',provider=model,
        destinations=sorted({d for r in catalog['routes'] for d in r['destinations']}),route_ids=[r['id'] for r in routes],
        tools=['list_routes','read_route','update_trip','load_skill','calculate_dates','handoff'])
    cfg['policy'].update(max_rounds=8,timeout_seconds=180)
    with sessions() as db:
        release=put(db,'release',compile_release(cfg,[],routes,trial=True));release_id=release.id;db.commit()
    for route in catalog['routes']:
        if route['id'] in complete:continue
        with sessions() as db:
            customer=put(db,'customer',Customer(display_name='Isolated route rehearsal').model_dump(mode='json'),owner='route-eval')
            trip=put(db,'trip',TripNeeds(customer_id=customer.id).model_dump(mode='json'),owner='route-eval')
            s=put(db,'session',{'release_id':release_id,'mode':'zh_sales','trip_id':trip.id},owner='route-eval')
            trip.payload={**trip.payload,'conversation_ids':[s.id]};customer.payload={**customer.payload,'trip_ids':[trip.id]}
            sid=s.id;db.commit()
        result={'route_id':route['id'],'release_id':release_id,'session_id':sid,'turns':[],'quality':'pending_manual_review'}
        questions=[f"我看到「4–6人小團」的廣告，想了解{route['name']}。先說一下這條行程有什麼特色？",
            '我們一家三口，有一個8歲小孩。日期還沒定，先想知道是不是每天都要換酒店？',
            '暫時不加好友，在這裡聊就好。最在意小孩會不會太累，請按這條路線的資料說明。']
        for question in questions:
            with sessions() as db:
                s=db.get(Record,sid);put(db,'message',{'role':'user','content':question},owner=sid);s.revision+=1
                job=Job(kind='reception',dedup_key='route-eval-'+uid(),owner=sid,status='running',payload={'revision':s.revision})
                db.add(job);db.commit();jid=job.id
            try:await reception(sessions,jid)
            except Exception as exc:result['error']=type(exc).__name__+': '+str(exc)[:300]
            with sessions() as db:
                messages=list(db.scalars(select(Record).where(Record.kind=='message',Record.owner==sid).order_by(Record.created_at,Record.id)))
                replies=[m.payload['content'] for m in messages if m.payload.get('role')=='assistant']
                s=db.get(Record,sid);trip=db.get(Record,s.payload['trip_id']);job=db.get(Job,jid)
                result['turns'].append({'question':question,'answer':replies[-1] if replies else '',
                    'job_status':job.status,'metrics':job.result,'trip':trip.payload})
            if result.get('error'):break
        results.append(result);output.write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf8')
        print(route['id'],len(result['turns']),result.get('error','captured; quality pending'),flush=True)

if __name__=='__main__':asyncio.run(main())
