"""Destination-specific knowledge must not silently become a different trip's terms."""
import json

import pytest

from beta.catalog import Entity
from beta.catalog_actions import read_call
from beta.catalog_execution import CatalogExecutor, article_scope
from beta.catalog_runtime import product_method_context, update_method_scope
from beta.db import Record
from scripts.advisor_transfer import WORK
from test_catalog_execution import E, context


def prepared_session(context):
    factory, snap = context
    for key, kind, regions in (
            ('first', 'destination', []), ('second', 'destination', []),
            ('q1', 'knowledge', ['first']), ('q2', 'knowledge', ['second']),
            ('global', 'knowledge', []), ('shared', 'knowledge', ['first', 'second'])):
        obj = Entity(id=key, kind=kind, destination_ids=regions, names={'en':key+' hotel'},
                     evidence=[E], status='approved', source_version='v1')
        snap['catalog']['entities'].append(obj.model_dump(mode='json'))
    with factory.begin() as db:
        trip = db.get(Record, 'trip')
        trip.payload = {**trip.payload, 'destination':dict(state='known', value='first')}
    return factory, snap


def test_explicit_queries_and_company_facts_survive_scope_and_prefetch(context):
    factory, snap = prepared_session(context)
    with factory.begin() as db:
        session = db.get(Record, 'session')
        executor = CatalogExecutor(db, session, snap, session.revision)
        args = dict(query='hotel', kinds=['knowledge'])
        prepared = read_call(snap, 'search_catalog', args, mode='platform')
        first = executor.execute('search_catalog', args, 'first-search', prepared)
        assert {m['entity']['id'] for m in first['matches']} == {'q1','shared','global'}
        assert 'q2' not in json.dumps(first)
        assert 'q2' in json.dumps(prepared)
        second = executor.execute('search_catalog', {**args, 'destination_ids':['second']}, 'switch')
        assert {m['entity']['id'] for m in second['matches']} == {'q2','shared'}
        args = dict(ids=['q2'])
        raw = read_call(snap, 'read_catalog', args, mode='platform')
        assert raw['status'] == 'success'
        denied = executor.execute('read_catalog', args, 'mismatch', raw)
        assert denied['reason'] == 'knowledge_destination_mismatch'
        assert 'q2' not in json.dumps(denied)
        assert executor.execute('read_catalog', args, 'mismatch') == denied
        assert executor.execute('read_catalog', dict(ids=['second','q2']), 'compare')['status']=='success'
        assert executor.execute('read_catalog', dict(ids=['global']), 'common')['status']=='success'
        assert executor.execute('search_catalog', dict(query='hotel', kinds=['destination']),
                                'discover')['status']=='success'


def test_correction_and_ambiguous_destination(context):
    _, snap = prepared_session(context)
    snap['catalog']['entities'].append(dict(id='tour',status='approved',kind='route',destination_ids=['first']))
    for value in ('unknown','second',None,['first','second']):
        assert not article_scope(snap, dict(destination=dict(state='inferred',value=value)), {})
    trip = dict(destination=dict(state='known',value='second',updated_event_revision=2),
                selected_route=dict(state='known',value='tour',updated_event_revision=1))
    assert article_scope(snap, trip, {}) == {'second'}
    trip['selected_route']['updated_event_revision']=3
    assert article_scope(snap, trip, {}) == {'first'}
    assert article_scope(snap, trip, {'ids':['second']}) == {'second'}


def test_an_article_is_not_a_selection_or_a_regional_method():
    ctx = {'method_entity_ids':[]}
    update_method_scope(ctx, 'search_catalog', {}, dict(status='success',
        matches=[dict(entity=dict(kind='knowledge'),destination_ids=['other'])]))
    assert '_search_region' not in ctx
    update_method_scope(ctx, 'read_catalog', {'ids':['faq']}, dict(status='success'))
    snap = dict(digest='test', config=dict(tools=['load_skill','read_catalog']), rules=[], catalog=dict(
        entities=[dict(id='faq',kind='knowledge',status='approved',destination_ids=['other'])]))
    assert product_method_context(snap, 'sales', ctx)==[]


@pytest.fixture(scope='module')
def reviewed_pair():
    from scripts.advisor_delivery_review import OUT, compile_review, read
    if not (OUT/'candidate.json').is_file():
        pytest.skip('Reviewed local candidate unavailable')
    before = read(WORK/'candidate.json')
    after = read(OUT/'candidate.json')
    assert after == compile_review()
    return before, after


def test_revised_candidate_and_all_feedback_locators(reviewed_pair):
    from scripts.advisor_feedback_audit import audit, without_evidence
    before, after = reviewed_pair
    original, revised = audit(before), audit(after)
    assert len(original)==len(revised)==142
    assert all(not r['missing'] for r in revised)
    diffs = [{k for k,v in a['trace'].items()
              if without_evidence(v) != without_evidence(b['trace'][k])}
             for a,b in zip(original, revised, strict=True)]
    assert sum(map(bool, diffs)) == 62
    assert set.union(*diffs) == {'s.reengagement','r.sales_contact','s.pricing','d.tibet'}
    for key in ('prices','financial_terms','materials','introductions'):
        assert before['catalog'][key] == after['catalog'][key]
    changed = [b['id'] for a,b in zip(before['catalog']['entities'],after['catalog']['entities'],strict=True)
               if without_evidence(a)!=without_evidence(b)]
    assert changed==['au-cn-p11']


def test_replay_1276_original_arguments_on_both_versions(context, reviewed_pair):
    from scripts.advisor_transfer import read
    path = WORK / 'flash/market/1276/result.json'
    if not path.is_file():
        pytest.skip('Reviewed local dialogue unavailable')
    tape = read(path)['dialogue']
    search = tape[1]['tool_evidence'][2]
    detail = tape[2]['tool_evidence'][0]
    assert search['name']=='search_catalog' and not search['arguments'].get('destination_ids')
    assert detail['arguments']['ids']==['3-s15-q1']
    assert len(search['result']['matches'])==8
    assert all(x['destination_ids']==['tibet'] for x in search['result']['matches'])
    factory, _ = context
    for snap in reviewed_pair:
        with factory.begin() as db:
            session = db.get(Record,'session')
            session.payload={**session.payload,'mode':'sales'}
            db.get(Record,'trip').payload=tape[0]['trip']
            db.flush()
            ex = CatalogExecutor(db, session, snap, session.revision)
            results = [ex.execute(x['name'],x['arguments'],x['name']+snap['digest'],x['result'])
                       for x in (search,detail)]
            assert results[0]['query_scope']['article_destinations']==['beijing']
            assert '3-s15-q1' not in json.dumps(results)
            assert all(not m['destination_ids'] or 'beijing' in m['destination_ids']
                       for m in results[0]['matches'])
            assert results[1]['reason']=='knowledge_destination_mismatch'
            ctx={'trip':tape[0]['trip'],'method_entity_ids':[]}
            for action, result in zip((search,detail),results,strict=True):
                update_method_scope(ctx,action['name'],action['arguments'],result)
            assert all(m['method_id']!='tibet-sales-advisor' for m in product_method_context(snap,'sales',ctx))


def test_first_message_discovery_protects_article_search_without_selecting_trip(reviewed_pair):
    from beta.catalog_actions import CONTRACTS
    from beta.catalog_runtime import article_hint
    from beta.catalog_execution import scoped_catalog_read
    for snap in reviewed_pair:
        ctx = {'method_entity_ids':[]}
        update_method_scope(ctx,'search_catalog',{},dict(status='success',
            matches=[dict(entity=dict(kind='route'), destination_ids=['jiangnan'])]))
        hint = article_hint(snap, ctx)
        assert hint=='jiangnan'
        args = CONTRACTS['search_catalog'][0](query='酒店',kinds=['knowledge']).model_dump()
        hits = scoped_catalog_read(snap,'sales',{},'search_catalog',args,None,hint)
        assert hits['matches']
        assert all(not r['destination_ids'] or 'jiangnan' in r['destination_ids'] for r in hits['matches'])
        update_method_scope(ctx,'search_catalog',args,hits)
        assert article_hint(snap,ctx)=='jiangnan' and not ctx['method_entity_ids']
        ctx = {'method_entity_ids':['beijing-5d','jiangnan-5d']}
        assert article_hint(snap,ctx) is None
        ctx = {'method_entity_ids':[],'active_release_id':'current',
               'last_text_discussion':{'ids':['beijing-5d'],'release_id':'current'}}
        assert article_hint(snap,ctx)=='beijing'
        ctx['active_release_id']='new'
        assert article_hint(snap,ctx) is None
