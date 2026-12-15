from copy import deepcopy

import pytest

from beta.catalog import Catalog, Entity
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.catalog_runtime import model_input
from beta.db import Job, Record
from beta.catalog_execution import CatalogExecutor
from beta.presentation_context import model_tool_result
from test_catalog_execution import context, execute


def entity(key, kind='route', **kw):
    return Entity(id=key, kind=kind, names={'en':key}, status='approved', source_version='v1',
                  evidence=[{'source_id':'sheet','source_kind':'business_document'}], **kw)


@pytest.fixture
def release():
    catalog = Catalog(entities=[
        entity('north','destination'), entity('south','destination'),
        entity('r',destination_ids=['north']), entity('s',destination_ids=['south']),
        entity('joint',destination_ids=['north','south'])])
    return compile_catalog_release(default_configuration('catalog'), catalog, trial=True)


def article(key, destinations, kind='knowledge'):
    return dict(entity=dict(id=key, kind=kind, summary='detail-'+key), destination_ids=destinations)


def scheduled():
    return dict(conversation_focus={'progress':{'trigger':'scheduled_review'}},
                active_release_id='approved',
                last_single_product_display=dict(product_id='r', release_id='approved'))


def test_current_and_previous_reads_keep_regional_index_without_unrelated_terms(release):
    data = scheduled()
    raw = dict(status='success', matches=[
        article('local',['north']),article('common',[]),article('cross',['north','south']),
        article('unrelated',['south']),article('alternative',['south'],'route')])
    data['retrieved_evidence'] = {'release_digest':release['digest'], 'sources':[
        dict(tool='search_catalog',arguments={},result=raw)]}
    original = deepcopy(data)
    text, scope = model_input(release,'sales',data)
    assert scope['destination_id']=='north' and scope['product_id']=='r'
    assert scope['stay_scope']['status']=='unverified'
    assert 'detail-unrelated' not in text and 'other_destination_index' in text
    view = model_tool_result('search_catalog', {}, raw, followup_scope=scope)
    assert [m['entity']['id'] for m in view['matches']]==['local','common','cross','alternative']
    assert view['other_destination_index']['entries']==[dict(id='unrelated',destination_ids=['south'])]
    assert 'detail-unrelated' not in str(view)
    for args, active in [({'destination_ids':['south']},scope), ({},None)]:
        assert model_tool_result('search_catalog',args,raw,followup_scope=active)==raw
    assert data==original


@pytest.mark.parametrize('change', [
    dict(conversation_focus={'progress':{'trigger':'guest_message'}}),
    dict(active_release_id='changed'), dict(last_single_product_display={}),
    dict(last_single_product_display=dict(product_id='joint',release_id='approved')),
    dict(trip={'discussing_routes':['r','s']}),dict(trip={'selected_route':dict(state='known',value='s')}),
    dict(method_entity_ids=['s']),dict(advisor_collaboration={'control':'other'}),
    dict(human_control={'owner':'advisor'})])
def test_no_inferred_filter_for_ambiguous_or_customer_led_sessions(release, change):
    assert model_input(release,'sales',{**scheduled(),**change})[1] is None


def test_no_foreign_only_answer_and_no_permission_expansion(release):
    release['config']['tools'].remove('present')
    _, scope = model_input(release,'sales',scheduled())
    assert 'present' not in str(scope)
    raw = dict(status='success',matches=[article('foreign',['south'])])
    view = model_tool_result('search_catalog',{},raw,followup_scope=scope)
    assert not view['matches'] and view['other_destination_index']['detail_count']==0
    release['config']['tools'].remove('read_catalog')
    assert model_input(release,'sales',scheduled())[1] is None


@pytest.mark.parametrize('lang',['en','zh'])
@pytest.mark.parametrize('modules',[[],['a']])
def test_unknown_stay_pattern_renders_only_uncertainty(context, lang, modules):
    factory, snapshot = context
    snapshot['catalog']['entities'].append(entity('r',module_ids=modules).model_dump(mode='json'))
    result = execute(context,'present',dict(kind='reply',ids=['r'],reply_fields=['stay_pattern'],
                                           display_language=lang))
    assert result['status']=='success' and not result['delivery_confirmed']
    with factory() as db:
        msg = db.get(Record,result['message_id']).payload
        record = msg['source_receipt']['fields']['stay_pattern']
        assert record['sequence']['reference_label_changes'] is None
        assert record['sequence']['status']=='insufficient_data' and record['modules']==modules
        assert ('need to check' if lang=='en' else '還要再核對') in msg['content']


def test_same_source_fields_are_not_new_value_when_silent(context):
    factory, snapshot = context
    snapshot['catalog']['entities'].append(entity('r').model_dump(mode='json'))
    args = dict(kind='reply', ids=['r'], reply_fields=['stay_pattern'], display_language='en')
    assert execute(context,'present',args,'initial')['turn_complete']
    with factory() as db:
        session = db.get(Record,'session')
        db.add(Job(id='due',owner=session.id,dedup_key='due',kind='followup',status='running'))
        db.commit()
        executor = CatalogExecutor(db,session,snapshot,session.revision,origin_job_id='due')
        duplicate = executor.execute('present',args,'silent')
        assert duplicate['already_presented'] and not duplicate['turn_complete']
        assert duplicate['reason']=='same_fields_in_silence' and 'message_id' not in duplicate
        mixed=executor.execute('present',{**args,'reply_fields':['stay_pattern','tip']},'mixed')
        assert mixed.get('retry_fields')==['tip'] and 'message_id' not in mixed
        db.commit()
        changed = {**args,'display_language':'zh'}
        assert executor.execute('present',changed,'translated')['turn_complete']
        db.commit()
        assert executor.execute('present',{**args,'follow_up':'Which days would work?'},'question')['turn_complete']
        db.commit()
    # A fresh guest-led question may require the same facts again.
    assert execute(context,'present',args,'explicit')['turn_complete']


def test_scheduled_search_limits_the_provider_projection_and_preserves_audit(tmp_path):
    import asyncio
    import json
    from sqlalchemy import select
    from beta.catalog_runtime import reception
    from beta.db import put
    from test_followup import setup

    sessions, job_id, sid = setup(tmp_path)
    with sessions() as db:
        session = db.get(Record,sid)
        version = db.get(Record,session.payload['release_id'])
        catalog = Catalog(entities=[
            entity('north','destination'),entity('south','destination'),
            entity('r',destination_ids=['north']),
            entity('n-article','knowledge',destination_ids=['north'],summary='Tips under review'),
            entity('s-article','knowledge',destination_ids=['south'],summary='Tips in south only')])
        version.payload = compile_catalog_release(version.payload['config'],catalog,trial=True)
        put(db,'presentation',dict(release_id=version.id,kind='recommendation',cards=[{'id':'r'}]),owner=sid)
        db.commit()

    class Probe:
        def __init__(self, *_):
            self.index=0

        async def stream(self, system, messages, *_):
            self.index+=1
            assert 'scheduled_product_scope' in system
            if self.index==1:
                yield dict(type='tool',id='search',name='search_catalog',
                           arguments=json.dumps(dict(query='Tips',kinds=['knowledge'])))
            else:
                result=json.loads(messages[-1]['content'])
                assert result['other_destination_index']['entries'][0]['id']=='s-article'
                assert 'Tips in south only' not in str(result) and 'Tips under review' in str(result)
                yield dict(type='tool',id='decision',name='wait',arguments=json.dumps({'reason':'No new terms'}))

    asyncio.run(reception(sessions,job_id,Probe))
    with sessions() as db:
        assert db.get(Record,sid).payload['followup']['status']=='waiting'
        records=list(db.scalars(select(Record).where(Record.owner==sid,Record.kind=='tool')))
        trace=next(t for t in records if t.payload['name']=='search_catalog')
        assert 'Tips in south only' in str(trace.payload['result']['matches'])
        assert 'other_destination_index' not in trace.payload['result']
        assert not db.get(Job,job_id).result['sent']
        assert len(list(db.scalars(select(Record).where(Record.owner==sid,Record.kind=='message'))))==1


def test_received_file_metadata_and_open_promises_require_session_evidence(context):
    from beta.consultation import work_context
    from beta.db import put
    factory,snapshot=context
    snapshot['config']['provider']='unconfigured'
    with factory() as db:
        session=db.get(Record,'session')
        put(db,'message',dict(role='user',content='The picture was a landmark.'),owner='session')
        put(db,'guest_image',dict(message_id='foreign',review='contact'),owner='other')
        put(db,'deliverable',dict(source_id='other-message',excerpt='Different guest',
            status='pending',channel='here'),owner='other')
        assert work_context(db,session)==dict(guest_attachments=[],image_review_pending=False,
                                               unfinished_help=[])
        image=put(db,'guest_image',dict(message_id='photo',review='pending',sha256='private'),owner='session')
        session.payload={**session.payload,'unreviewed_images':[image.id]}
        db.commit()
        view=work_context(db,session)
        assert view['image_review_pending']
        assert view['guest_attachments']==[dict(event_id='photo',review='pending')]
    execute(context,'present',dict(kind='consultation',customer_message='Would a check help?'),'offer')
    with factory() as db:
        assert not work_context(db,db.get(Record,'session'))['unfinished_help']
    promise='I will check the tipping policy and reply here.'
    args=dict(kind='consultation',customer_message=promise,commitment={'excerpt':promise,'channel':'here'})
    sent=execute(context,'present',args,'confirm')
    assert execute(context,'present',args,'confirm')==sent
    with factory() as db:
        [work]=work_context(db,db.get(Record,'session'))['unfinished_help']
        assert db.get(Record,work['task_id']).kind=='deliverable'
        assert work==dict(task_id=work['task_id'],purpose='promise',topic='',status='pending',
                          channel='here',source_id=sent['message_id'],excerpt=promise)


def test_endpoint_and_day_count_do_not_set_transport_or_overnight_terms():
    raw=dict(status='success',items=[dict(kind='route',id='r',facts=[
        dict(key='service',value='Starts at the airport')]),
        dict(kind='route',id='s',facts=[dict(key='excluded',value='Lunch')])])
    before=deepcopy(raw)
    first,second=model_tool_result('read_catalog',{},raw)['items']
    assert first['itinerary_scope']['fare_evidence_in_view']==[]
    assert second['itinerary_scope']['fare_evidence_in_view']==['excluded']
    assert all('outside_scope' not in i['itinerary_scope'] for i in [first,second])
    assert raw==before


def test_discovery_carries_only_public_and_applicable_service_context():
    from beta.catalog_service import CatalogService

    def fact(fid, key, **fields):
        return dict(id=fid, key=key, value=fid, status='approved',
                    evidence=[dict(source_id='guide',source_kind='business_document')],
                    **fields)

    faq=entity('faq','knowledge',facts=[
        fact('origin','product_scope',audience='customer'),
        fact('party','source_service_scope',audience='customer',scope={'service_modes':['private']}),
        fact('cost','source_service_scope',audience='internal'),
        fact('terms','reviewed_reference',audience='customer',qualifier_fact_ids=['origin','party'])])
    for mode in ['private','shared']:
        service=CatalogService(Catalog(entities=[faq]),mode=mode)
        match=service.search('faq',['knowledge'],[],{}, {})['matches'][0]
        conditions=match['planning_conditions']
        assert [v['id'] for v in conditions['product_scope']]==['origin']
        facts=service.read(['faq'],['reviewed_reference'])['items'][0]['facts']
        if mode=='private':
            assert [v['id'] for v in conditions['source_service_scope']]==['party']
            assert {f['id'] for f in facts[0]['qualifying_facts']}=={'origin','party'}
        else:
            assert 'source_service_scope' not in conditions
            assert not facts
