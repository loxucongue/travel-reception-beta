"""Historical search pages retain all pointers in the same order as the stored result."""
from copy import deepcopy

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from beta.advisor_context import prepare_advisor_context
from beta.business_clock import frozen_business_time
from beta.catalog import Catalog, Entity
from beta.catalog_actions import read_call
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.context import source_context
from beta.db import Base, put
from test_search_evidence import allowance


def release():
    evidence = [{'source_kind': 'business_document', 'source_id': 'sheet'}]
    entities = [Entity(id=key, kind=kind, names={'en': 'Sample ' + key},
                       evidence=evidence, status='approved', source_version='v1',
                       summary='Old sales copy', destination_ids=['area'] if key != 'area' else [],
                       duration_days=dict(state='known', value=8, evidence=evidence)
                       if kind == 'route' else {})
                for key, kind in [('area', 'destination'), ('a', 'route'), ('k', 'knowledge'),
                                  ('b', 'route'), ('c', 'route'), ('e', 'experience')]]
    return compile_catalog_release(default_configuration('catalog'), Catalog(entities=entities), trial=True)


@pytest.mark.parametrize('trigger', ['guest_message', 'scheduled_review'])
@pytest.mark.parametrize('kinds', [['route'], ['route', 'knowledge', 'experience']])
@pytest.mark.parametrize('query', ['Sample', 'unmatchedword'])
def test_discovery_cross_turn_reconstructs_the_original_search_page(trigger, kinds, query):
    snap = release()
    trip = {**allowance(5), 'destination': dict(state='known', value='area')}
    args = dict(query=query, kinds=kinds, constraints={'duration_days': 8} if query == 'Sample' else {})
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    with frozen_business_time('2026-12-06T12:00:00+08:00'), Session(engine) as db:
        raw = read_call(snap, 'search_catalog', args, mode='sales')
        ids = [row['entity']['id'] for row in raw['matches']]
        assert len(ids) == (3 if len(kinds) == 1 else 5)
        put(db, 'trip', trip, id='t')
        put(db, 'session', {'trip_id': 't', 'mode': 'sales'}, id='s')
        stored = put(db, 'tool', dict(name='search_catalog', arguments=args, result=raw,
                                      release_digest=snap['digest']), owner='s')
        before = deepcopy(raw)
        prior = source_context(db, 's', snap, mode='sales')
        projected = prior['sources'][0]['result']
        assert len(projected['route_index']['entries']) == 3
        assert len(projected['matches']) == len(ids) - 3
        data = {'retrieved_evidence': prior, 'trip': trip,
                'conversation_focus': {'progress': {'trigger': trigger}}}
        view = prepare_advisor_context(snap, 'sales', data)
        result = view['retrieved_evidence']['sources'][0]['result']
        pointers = result['previous_candidates']
        assert [item['id'] for item in pointers] == ids
        assert set(result) == {'previous_candidates', 'scope'}
        for item in pointers:
            assert item['destination_ids'] == ['area']
            assert set(item) <= {'id', 'kind', 'names', 'destination_ids'}
            assert ('names' in item) == (item['kind'] != 'knowledge')
        assert stored.payload['result'] == before
        assert 'route_index' in projected
    engine.dispose()


def test_duplicate_prior_results_keep_first_rank_and_do_not_touch_a_current_read():
    snap = release()
    result = {'matches': [{'entity': {'kind': 'route', 'id': 'b'}},
                          {'entity': {'kind': 'route', 'id': 'a'}}],
              'route_index': {'entries': [{'id': 'a', 'position': 0, 'names': {'en': 'Sample a'}}]}}
    old = dict(tool='search_catalog', source_call_id='s', result=result)
    current = dict(old, source_call_id='other', requested_now=True)
    data = {'conversation_focus': {'progress': {'trigger': 'scheduled_review'}},
            'retrieved_evidence': {'release_digest': snap['digest'], 'sources': [old, current]}}
    past, fresh = prepare_advisor_context(snap, 'sales', data)['retrieved_evidence']['sources']
    assert past['result']['previous_candidates'] == [
        {'id': 'a', 'kind': 'route', 'names': {'en': 'Sample a'}}, {'id': 'b', 'kind': 'route'}]
    assert fresh == current
