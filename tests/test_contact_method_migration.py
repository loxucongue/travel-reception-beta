"""Source integrity and real execution wiring; scripted providers do not prove semantics."""
import asyncio
import copy
import json
import pytest
from sqlalchemy import select
from beta.catalog_actions import read_call
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.catalog_runtime import prompt, reception
from beta.db import Record, Job, put
from beta.scoped_rules import resolve_rules
from scripts.lifecycle_catalog import lifecycle_catalog, ROOT
from scripts.lifecycle_knowledge import reviewed_business_methods
from test_followup_schedule import origin


@pytest.fixture(scope='module')
def snapshot():
    graph,_=lifecycle_catalog()
    cfg=default_configuration('contact-migration');cfg['provider']='test'
    return compile_catalog_release(cfg,graph.model_dump(mode='json'),trial=True)


@pytest.mark.parametrize('mode', ['sales','platform'])
def test_channel_knowledge_and_method_are_reachable_in_both_modes(snapshot, mode):
    response=read_call(snapshot,'search_catalog',{'query':'wxid_','kinds':['knowledge']},mode=mode)
    assert response['status']=='success'
    assert response['matches'][0]['entity']['id']=='knowledge-contact-options'
    details=read_call(snapshot,'read_catalog',{'ids':['knowledge-contact-options'],'detail_level':'complete'},mode=mode)
    facts={f['key']:f['value'] for f in details['items'][0]['facts']}
    assert facts['brand_name']=='China2Go'
    assert facts['contact_channels']==['LINE','微信','电话','WhatsApp','Email']
    assert 'wxid_' in facts['wechat_original_id']
    assert 'china2go-cits' not in json.dumps(details)
    rules=resolve_rules(snapshot['rules'],mode=mode)
    assert {'business-identity-method','contact-channel-method'} <= {r['id'] for r in rules}
    context=prompt(snapshot,mode)
    assert 'contact-channel-method' in context
    assert snapshot['config']['modes'][mode]['proactive_contact']==(mode=='sales')


@pytest.mark.parametrize('mutation',['source_hash','quote','pointer','approved'])
def test_changed_provenance_cannot_silently_enter_candidate(mutation):
    review=json.loads((ROOT/'docs/flash-hardening-20261205/contact-method-review.json').read_text(encoding='utf8'))
    if mutation=='source_hash':review['sources'][0]['sha256']='0'*64
    elif mutation=='quote':review['rules'][0]['evidence'][0]['quote']='Made-up brand'
    elif mutation=='pointer':review['rules'][0]['evidence'][0]['pointer']=''
    else:review['business_approved']=True
    with pytest.raises(ValueError):reviewed_business_methods(ROOT,review)


@pytest.mark.parametrize('mode,value,content',[
    ('sales','unusable','我的微信是wxid_example123'),
    ('platform','unusable','My WeChat is wxid_example123'),
    ('sales','provided','Please use example@example.invalid'),
    ('platform','provided','Please use example@example.invalid'),
])
def test_model_can_read_policy_then_commit_sourced_contact_without_forced_handoff(tmp_path,snapshot,mode,value,content):
    sessions,jid,sid=origin(tmp_path)
    with sessions() as db:
        s=db.get(Record,sid)
        r=db.get(Record,s.payload['release_id']);r.payload=copy.deepcopy(snapshot)
        s.payload={**s.payload,'mode':mode}
        u=put(db,'message',{'role':'user','content':content},owner=sid);uid=u.id
        db.commit()
    class Model:
        def __init__(self,_):self.step=0
        async def stream(self,system,messages,*args,**kwargs):
            self.step+=1
            assert 'contact-channel-method' in system
            if self.step==1:
                yield {'type':'tool','id':'read','name':'read_catalog','arguments':json.dumps({'ids':['knowledge-contact-options'],'dimensions':['wechat_original_id','contact_channels']})}
            elif self.step==2:
                assert 'wechat_original_id' in json.dumps(messages)
                assert 'configured_rule_id' in json.dumps(messages)
                assert snapshot['rules'][0]['id'] in system
                yield {'type':'tool','id':'contact','name':'update_communication','arguments':json.dumps({
                    'field':'contact_status','value':value,'source_id':uid,'quote':content})}
            else:yield {'type':'text','text':'We can continue the itinerary discussion here.'}
    asyncio.run(reception(sessions,jid,Model))
    with sessions() as db:
        s=db.get(Record,sid);state=s.payload['communication']['contact_status']
        assert state['value']==value and state['evidence'][0]['source_id']==uid
        assert not s.payload.get('handoff')
        assert db.get(Job,jid).status=='completed'
        assert not list(db.scalars(select(Job).where(Job.owner==sid,Job.kind=='followup')))


def test_new_method_review_is_part_of_replay_fingerprint():
    from scripts.run_lifecycle_population import runtime_fingerprint
    assert 'docs/flash-hardening-20261205/contact-method-review.json' in runtime_fingerprint()['files']
