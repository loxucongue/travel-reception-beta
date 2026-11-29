"""Small paid diagnostic, explicitly not full acceptance or business approval."""
import asyncio,json,sys,hashlib,argparse,os
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUTPUT=ROOT/'docs/tibet-stage1'/('model-diagnostic-'+__import__('datetime').datetime.now().strftime('%Y%m%d-%H%M%S')+'.json')
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'scripts'))
from sqlalchemy import select
from beta.db import Record,Job,put,uid
from beta.catalog import Catalog
from beta.catalog_release import default_configuration,compile_catalog_release
from beta.catalog_runtime import reception
from beta.domain import TripNeeds
from beta.business_clock import frozen_business_time
from scripts.audit_tibet_evidence import verify


def diagnostic_catalog():
    raw=json.loads((ROOT/'seed/tibet-v2/catalog.json').read_text(encoding='utf8'))
    selected={'peach_11d_2027':{'route.11.scope-0','route.11.scope-1','route.11.applicability-0','route.11.overview-0','route.11.overview-1','route.11.days-0',
        'peach_11d_2027.followup_20261019_tea-0','peach_11d_2027.followup_20261019_tea-1'},
        'peach_9d_2027':{'route.9.scope-0','route.9.scope-1','route.9.applicability-0','route.9.overview-0','route.9.overview-1','route.9.overview-2','route.9.days-0'}}
    entities=[]
    module_ids={mid for item in raw['entities'] if item['id'] in selected for mid in item['module_ids']}
    for item in raw['entities']:
        if item['id'] in module_ids:
            for fact in item['facts']:
                assert all(verify(e,ROOT/'seed/legacy',fact['value'])['status']=='source_verified' for e in fact['evidence'])
                fact['status']='approved'
            entities.append({**item,'status':'approved','destination_ids':[]})
            continue
        if item['id'] not in selected:continue
        facts=[f for f in item['facts'] if f['id'] in selected[item['id']]]
        assert {f['id'] for f in facts}==selected[item['id']]
        for fact in facts:
            assert all(verify(e,ROOT/'seed/legacy',fact['value'])['status']=='source_verified' for e in fact['evidence'])
            fact.update(status='approved',audience='customer')
        entities.append({**item,'facts':facts,'status':'approved','destination_ids':[],
            'experience_ids':[],'offer_ids':[],'material_ids':[],
            'summary':'桃花线路参考；仅本诊断已核对的事实可用，价格、图片和其他安排未纳入。'})
    return Catalog(entities=entities)


async def run(model='flash',thinking='disabled'):
    # Existing environment loader uses the cumulative ledger; never initialize a new budget.
    import sqlite3
    with sqlite3.connect('file:'+str(ROOT/'private/real-acceptance.db')+'?mode=ro',uri=True) as c:
        assert c.execute("select count(*) from records where id='model-budget'").fetchone()[0]==1
    from scripts.rehearsal_environment import environment
    sessions=environment()
    profiles=json.loads(os.environ['MODEL_PROFILES'])
    profiles[model]['thinking']=thinking
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    with sessions() as db:before=db.get(Record,'model-budget').payload['reserved_cny']
    cfg=default_configuration('diagnostic-only');cfg['provider']=model;cfg['policy'].update(max_rounds=5,max_output_tokens=1200)
    snapshot=compile_catalog_release(cfg,diagnostic_catalog(),trial=True)
    cases=[('zh','sales',['想看桃花，但还没决定玩几天。','9天和11天，去珠峰有什么不同？']),
           ('en','platform',['I want to see Tibetan spring blossoms but have not chosen a tour.','Does the nine-day trip include Everest? Please keep chatting here.'])]
    report={'kind':'diagnostic_only','business_approved':False,'complete_suite':False,'release_digest':snapshot['digest'],
            'model_spec':snapshot['model_spec'],'catalog_digest':hashlib.sha256(json.dumps(snapshot['catalog'],sort_keys=True).encode()).hexdigest(),'cases':[]}
    with frozen_business_time('2026-11-28T12:00:00+08:00'):
        for language,mode,turns in cases:
            with sessions() as db:
                release=put(db,'release',snapshot,owner='tibet-diagnostic')
                trip=put(db,'trip',TripNeeds(customer_id='diagnostic').model_dump(mode='json'))
                s=put(db,'session',{'release_id':release.id,'trip_id':trip.id,'mode':mode,'evaluation':'diagnostic-only'})
                db.commit();sid=s.id
            row={'language':language,'session_id':sid,'turns':[]}
            for text in turns:
                with sessions() as db:
                    s=db.get(Record,sid);s.revision+=1
                    message=put(db,'message',{'role':'user','content':text},owner=sid)
                    j=Job(kind='evaluation_turn',owner=sid,status='running',dedup_key=uid(),payload={'revision':s.revision,'message_id':message.id})
                    db.add(j);db.commit();jid=j.id
                try:await reception(sessions,jid)
                except Exception as exc:
                    row['error']=type(exc).__name__+': '+str(exc)
                    with sessions() as db:
                        j=db.get(Job,jid);j.status='failed';j.error=row['error'];db.commit()
                    break
                with sessions() as db:
                    j=db.get(Job,jid);m=db.get(Record,j.result.get('message_id',''))
                    row['turns'].append({'customer':text,'reply':m.payload['content'] if m else None,'result':j.result})
            with sessions() as db:
                row['tools']=[r.payload for r in db.scalars(select(Record).where(Record.owner==sid,Record.kind=='tool').order_by(Record.created_at))]
            report['cases'].append(row)
            OUTPUT.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    with sessions() as db:after=db.get(Record,'model-budget').payload['reserved_cny']
    report['cost_or_reserved_cny']=after-before
    OUTPUT.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'report':str(OUTPUT),'cases':len(report['cases']),'cost_or_reserved_cny':after-before,'errors':[r.get('error') for r in report['cases']]}))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--model',choices=['flash','pro'],default='flash')
    parser.add_argument('--thinking',choices=['enabled','disabled'],default='disabled')
    args=parser.parse_args()
    asyncio.run(run(args.model,args.thinking))
