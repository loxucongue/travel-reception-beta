"""Real generation for three explicitly synthetic, isolated annotations."""
import asyncio,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.rehearsal_environment import environment
from scripts.real_acceptance import knowledge
from beta.config import seed_config,compile_release
from beta.db import Record,Job,put,public,uid
from beta.learning import learn,check_candidate
from sqlalchemy import select

async def main():
    s=environment();results=[]
    cases=[('fact','北京标准5天有早餐吗？','没有早餐。','事实错误：现有北京标准5天资料包含酒店早餐。','按资料回答含酒店早餐，午晚餐不含。'),
        ('communication','我还没决定时间，先了解一下。','哪天？几个人？预算？要加LINE吗？','沟通方式：客户时间未定，不应该一次连问四项。','先承接未定，给一点有依据的介绍，最多追问当前必要的一项。'),
        ('context','我们两位；更正一下，是三位。','记下了，两位。','会话记忆和最新更正遗漏；需要开发修正状态读写，不能追加全局话术掩盖。','采用最新明确人数，修复原需求记录被覆盖的实现问题。')]
    for category,question,answer,reason,expected in cases:
        with s() as db:
            cfg=seed_config();cfg['provider']='flash';cfg['knowledge_ids']=[k['id'] for k in knowledge()]
            release=put(db,'release',{**compile_release(cfg,knowledge()),'trial_only':True})
            session=put(db,'session',{'release_id':release.id,'mode':'zh_sales','synthetic_learning_test':True})
            user=put(db,'message',{'role':'user','content':question},owner=session.id)
            response=put(db,'message',{'role':'assistant','content':answer,'synthetic_bad_example':True},owner=session.id)
            annotation=put(db,'annotation',{'message_id':response.id,'rating':'problem','reason':reason,'expected':expected,'scope':['北京'],
                'snapshot':{'release':public(release),'session':public(session),'events':[public(user),public(response)]}},owner='acceptance')
            j=Job(kind='learning',dedup_key=uid(),status='running',owner=annotation.id,payload={});db.add(j);db.commit();jid=j.id
        try:
            await learn(s,jid)
            with s() as db:
                cid=db.get(Job,jid).result['candidate_id'];c=db.get(Record,cid)
                chk=db.scalar(select(Job).where(Job.kind=='candidate_check',Job.owner==cid));chk.status='running';db.commit();chkid=chk.id
            check_candidate(s,chkid)
            with s() as db:
                c=db.get(Record,cid)
                results.append({'expected_category':category,'candidate':public(c),'status':'generated_not_published'})
        except Exception as exc:
            results.append({'expected_category':category,'failure':type(exc).__name__+': '+str(exc)[:200]})
        print(category,results[-1].get('status',results[-1].get('failure')),flush=True)
    Path('private/real-learning.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf8')

if __name__=='__main__':asyncio.run(main())
