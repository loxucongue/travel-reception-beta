from datetime import date,datetime,timedelta
import json
import pytest
from beta.catalog import Catalog,CatalogPrice,Entity,PricePrerequisite
from beta.catalog_actions import read_call
from beta.catalog_service import CatalogService
from beta.catalog_release import compile_catalog_release,default_configuration
from beta.db import Record,put
from beta.price_prerequisites import prerequisite_token,InvalidAcknowledgement
from beta.business_clock import frozen_business_time
from test_catalog_execution import context,execute
from test_boundaries import env,client

E={'source_id':'supplier-sheet','source_kind':'business_document','sha256':'a'*64,'quote':'PRIVATE adjacent source text'}
ARGS={'product_id':'r','departure':'2027-10-10','party_size':2,'children':0,'group_type':'shared'}


def graph():
    return Catalog(entities=[Entity(id='r',kind='route',names={'en':'Route'},supplier_id='s',
        offer_ids=['fare'],source_version='1',evidence=[E],status='approved')],prices=[CatalogPrice(
        id='fare',product_id='r',supplier_id='s',audience='customer',kind='retail',amount='7300',unit='person',
        valid_from=date(2027,10,10),valid_until=date(2027,10,10),party_min=1,party_max=5,
        group_type='shared',evidence=[E],status='approved',eligibility={'minimum_notice_days':30,'evidence':[E],'status':'approved'},
        prerequisites=[PricePrerequisite(id='season',description='Road closures are possible; explain and confirm the customer still chooses this date.',evidence=[E],status='approved')])])


def prepare(context):
    context[1]['catalog']=graph().model_dump(mode='json');context[1]['config']['tools'].append('quote')
    with context[0]() as db:
        warning=put(db,'message',{'role':'assistant','content':'Road closure is possible for that date; do you still want it?','release_id':'release'},owner='session',id='warning')
        warning.created_at=datetime(2026,12,5,1)
        customer=put(db,'message',{'role':'user','content':'Yes, I understand, still October 10.'},owner='session',id='acceptance')
        customer.created_at=warning.created_at+timedelta(minutes=1)
        put(db,'message',{'role':'user','content':'Two adults, no children.'},owner='session',id='party-source')
        db.commit()
    execute(context,'update_trip',{'field':'composition','party_composition':{'adults':2,'children':0},
        'state':'known','source_id':'party-source','quote':'Two adults, no children.'},'record-party')
    p=graph().prices[0]
    return {'token':prerequisite_token(p,p.prerequisites[0]),'disclosure_source_id':'warning','customer_source_id':'acceptance','quote':'Yes, I understand, still October 10.'}


def test_pure_quote_returns_actionable_condition_without_price_or_source_excerpt():
    result=CatalogService(graph(),today=date(2026,12,5)).quote(**ARGS)
    assert result['status']=='needs_customer_confirmation' and result['offers']==[]
    assert result['missing']==[] and result['unresolved_customer_inputs']==['price_prerequisite_acknowledgement']
    assert result['customer_prerequisites'][0]['description']
    assert '7300' not in json.dumps(result) and 'PRIVATE' not in json.dumps(result)


def test_verified_customer_source_unlocks_only_this_quote_not_permanent_consent(context):
    ack=prepare(context)
    with frozen_business_time('2026-12-05T09:00:00+08:00'):
        result=execute(context,'quote',{**ARGS,'acknowledgements':[ack]},'ack')
        assert result['offers'][0]['total']=='14600'
        assert result['offers'][0]['acknowledged_prerequisites'][0]['token']==ack['token']
        assert not result['booking'] and result['availability']['state']=='unknown'
        assert execute(context,'quote',ARGS,'no-ack')['status']=='needs_customer_confirmation'
        # Unauthenticated pure dispatch (including speculative reads) cannot use model-supplied consent.
        assert read_call(context[1],'quote',{**ARGS,'acknowledgements':[ack]})['offers']==[]
        assert execute(context,'quote',{**ARGS,'acknowledgements':[ack]},'ack')==result
    with context[0]() as db:assert 'acknowledgements' not in db.get(Record,'session').payload


@pytest.mark.parametrize('failure',['foreign_customer','foreign_disclosure','invented','assistant_as_customer','customer_as_disclosure','progress','before','bad_excerpt','whitespace','old_release','stale_token','duplicate'])
def test_invalid_sources_or_versions_do_not_authorize_amount(context,failure):
    ack=prepare(context)
    with context[0]() as db:
        c=db.get(Record,'acceptance');w=db.get(Record,'warning')
        if failure=='foreign_customer':c.owner='elsewhere'
        elif failure=='foreign_disclosure':w.owner='elsewhere'
        elif failure=='invented':ack['customer_source_id']='absent'
        elif failure=='assistant_as_customer':c.payload={**c.payload,'role':'assistant'}
        elif failure=='customer_as_disclosure':w.payload={**w.payload,'role':'user'}
        elif failure=='progress':w.kind='progress'
        elif failure=='before':c.created_at=w.created_at-timedelta(seconds=1)
        elif failure=='bad_excerpt':ack['quote']='invented acceptance'
        elif failure=='whitespace':ack['quote']=' '
        elif failure=='old_release':w.payload={**w.payload,'release_id':'old'}
        elif failure=='stale_token':context[1]['catalog']['prices'][0]['amount']='7400'
        db.commit()
    acknowledgements=[ack,ack] if failure=='duplicate' else [ack]
    with pytest.raises(InvalidAcknowledgement) as caught:execute(context,'quote',{**ARGS,'acknowledgements':acknowledgements})
    assert caught.value.tool_result['status']=='invalid_arguments'
    assert '7300' not in str(caught.value.tool_result)


def test_customer_acknowledgement_does_not_bypass_other_price_conditions(context):
    ack=prepare(context)
    with frozen_business_time('2026-12-05T09:00:00+08:00'):
        for i,patch in enumerate([{'children':1},{'departure':'2027-10-11'},{'party_size':6},{'group_type':'private'}]):
            result=execute(context,'quote',{**ARGS,**patch,'acknowledgements':[ack]},'other-'+str(i))
            if 'children' in patch or 'party_size' in patch:
                assert result['reason']=='quote_counts_not_bound_to_customer' and 'offers' not in result
            else:
                assert result['offers']==[]
    with frozen_business_time('2027-10-01T09:00:00+08:00'):
        assert execute(context,'quote',{**ARGS,'acknowledgements':[ack]},'late')['offers']==[]


def test_prerequisite_review_is_required_before_release_and_tool_exposure():
    g=graph();g.prices[0].prerequisites[0].status='imported'
    r=CatalogService(g,today=date(2026,12,5)).quote(**ARGS)
    assert r['offers']==[] and r['missing']==['approved_price_prerequisites']
    with pytest.raises(ValueError,match='season'):compile_catalog_release(default_configuration('x'),g.model_dump(mode='json'))
    with pytest.raises(ValueError,match='reference'):
        CatalogPrice.model_validate({**graph().prices[0].model_dump(),'kind':'reference'})


def test_ali_migration_preserves_source_amount_notice_and_supplement():
    from scripts.lifecycle_catalog import lifecycle_catalog
    g,m=lifecycle_catalog();p=next(p for p in g.prices if p.id=='tibet_ali_15d:departures-5')
    d=m['price_prerequisite_review']['decisions'][0]
    assert str(p.amount)==d['original']['amount']=='26800'
    assert p.eligibility.minimum_notice_days==30 and p.valid_from==p.valid_until==date(2027,10,10)
    assert p.prerequisites[0].description==d['original']['conditions'][0]['value']['advisory']
    assert not p.conditions and not d['business_approved']
    assert str(next(t for t in g.financial_terms if t.id==p.id+':room-supplement').amount)=='6000'
    s=CatalogService(g,today=date(2026,12,5))
    assert s.quote(p.product_id,'2027-10-10',2,0,'shared')['status']=='needs_customer_confirmation'


def test_price_condition_edit_requires_review_and_keeps_frozen_release(env):
    c=client(env)
    with env[1]() as db:
        original=graph().model_dump(mode='json')
        record=put(db,'catalog',original,id='conditions')
        snapshot=compile_catalog_release(default_configuration('conditions'),original,trial=True)
        put(db,'release',snapshot,id='frozen-condition-release');db.commit()
    edited=graph().model_dump(mode='json');edited['prices'][0]['prerequisites'][0]['description']='Explain closure risk and accommodation changes.'
    r=c.put('/api/domain/catalog/conditions',json={'revision':1,'data':edited})
    assert r.status_code==200,r.text
    saved=r.json();p=saved['data']['prices'][0]
    assert p['status']==p['prerequisites'][0]['status']=='imported'
    r=c.post('/api/domain/catalog/conditions/prices/fare/review',json={'revision':saved['revision'],'decision':'approved','note':'Isolated test review of supplier condition'})
    assert r.status_code==200,r.text
    assert r.json()['data']['prices'][0]['prerequisites'][0]['status']=='approved'
    with env[1]() as db:
        assert db.get(Record,'frozen-condition-release').payload==snapshot


def test_runtime_uses_sources_after_pure_prefetch_without_an_extra_classifier(context):
    import asyncio
    from beta.catalog_runtime import reception
    from beta.db import Job
    ack=prepare(context);cfg=default_configuration('c');cfg['provider']='test'
    with context[0]() as db:
        put(db,'release',compile_catalog_release(cfg,graph(),trial=True),id='release')
        s=db.get(Record,'session')
        db.add(Job(id='quote-turn',kind='reception',owner=s.id,dedup_key='quote-turn',status='running',payload={'revision':s.revision}))
        db.commit()
    calls=[]
    class Model:
        def __init__(self,_):pass
        async def stream(self,system,messages,*args,**kwargs):
            calls.append(1)
            if len(calls)==1:
                yield {'type':'tool','id':'q','name':'quote','arguments':json.dumps({**ARGS,'acknowledgements':[ack]})}
            else:
                r=json.loads(messages[-1]['content'])
                assert r['offers'][0]['total']=='14600' and r['customer_prerequisites']==[]
                yield {'type':'text','text':'For your acknowledged conditions, the fare is CNY 14,600 for two; availability is not confirmed.'}
    with frozen_business_time('2026-12-05T09:00:00+08:00'):asyncio.run(reception(context[0],'quote-turn',Model))
    with context[0]() as db:
        assert db.get(Job,'quote-turn').status=='completed'
        assert not db.get(Record,'session').payload.get('handoff')
    assert len(calls)==2
