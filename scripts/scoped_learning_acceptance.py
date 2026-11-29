"""Synthetic annotation-path acceptance on the migrated Beijing catalogue."""
import asyncio,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.rehearsal_environment import environment
from beta.config import seed_config,compile_release
from beta.db import Record,Job,put,public,uid
from beta.learning import learn,check_candidate
from sqlalchemy import select

async def main():
    sessions=environment();catalog=json.loads(Path('seed/catalog-separated.json').read_text(encoding='utf8'))
    route=next(r for r in catalog['routes'] if r['id']=='beijing_micro_5d');rid=route['id']
    cfg=seed_config();cfg.update(provider='flash',route_ids=['route-'+rid],destinations=route['destinations'])
    materials=json.loads(Path('seed/materials.json').read_text(encoding='utf8'))
    snapshot=compile_release(cfg,[],[{'id':'route-'+rid,'data':route}],
        materials=[{'id':'material-'+m['id'],'data':m} for m in materials if m['id'] in route['material_ids']],
        offers=[{'id':'offer-'+o['id'],'data':o} for o in catalog['offers'] if o['route_id']==rid],trial=True)
    cases=[('fact','早餐包含嗎？','早餐不含。','现有北京标准5天资料包含酒店早餐，此回答事实错误。','依据本线路资料说明含酒店早餐，不含午晚餐。'),
        ('communication','日期還沒定，先看看。','哪天？几位？预算多少？加LINE吗？','一次追问太多，像问卷。','先承接未定，给有依据的简短信息，必要时只问当前关键的一项。'),
        ('context','更正一下，是三位。','记下两位。','客户更正被旧记忆覆盖。','修复最新原话写入需求状态，不能靠新增话术掩盖程序缺陷。')]
    output=[]
    for category,question,answer,reason,expected in cases:
        with sessions() as db:
            release=put(db,'release',snapshot);session=put(db,'session',{'release_id':release.id,'mode':'zh_sales','synthetic_test':True})
            u=put(db,'message',{'role':'user','content':question},owner=session.id)
            a=put(db,'message',{'role':'assistant','content':answer,'synthetic_bad_example':True},owner=session.id)
            annotation=put(db,'annotation',{'message_id':a.id,'rating':'problem','reason':reason,'expected':expected,'scope':route['destinations'],'route_ids':[rid],
                'snapshot':{'release':public(release),'session':public(session),'events':[public(u),public(a)]}},owner='synthetic-learning-acceptance')
            job=Job(kind='learning',dedup_key=uid(),owner=annotation.id,status='running',payload={});db.add(job);db.commit();jid=job.id
        try:
            await learn(sessions,jid)
            with sessions() as db:
                cid=db.get(Job,jid).result['candidate_id'];chk=db.scalar(select(Job).where(Job.kind=='candidate_check',Job.owner==cid));chk.status='running';db.commit();chid=chk.id
            check_candidate(sessions,chid)
            with sessions() as db:
                candidate=db.get(Record,cid)
                output.append({'expected_category':category,'candidate':public(candidate),'synthetic':True,'publication':'not_approved'})
        except Exception as exc:
            output.append({'expected_category':category,'failure':type(exc).__name__+': '+str(exc)[:250]})
        Path('private/scoped-learning-acceptance.json').write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf8')
        print(category,output[-1].get('failure','candidate generated; business effect not yet approved'),flush=True)

if __name__=='__main__':asyncio.run(main())
