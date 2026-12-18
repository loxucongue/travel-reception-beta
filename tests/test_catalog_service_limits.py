"""Reproduce partial lookups without the private customer replay corpus."""
from datetime import date
import json

import pytest

from beta.catalog import Catalog, CatalogFact, CatalogPrice, Entity
from beta.catalog_service import CatalogService, overnight_sequence
from beta.evidence_projection import compact_tool_history


SOURCE = [{'source_id':'review', 'source_kind':'business_document'}]


def fact(key, value, **kw):
    return CatalogFact(id=kw.pop('id',key), key=key, value=value, evidence=SOURCE,
                       **{'audience':'customer','status':'approved', **kw})


def route(name, facts, **kw):
    return Entity(id=name, kind='route', names={'en':name}, source_version='1',
                  status='approved', evidence=SOURCE, facts=facts, **kw)


@pytest.fixture
def service():
    car=route('car', [fact('included','Vehicle for the party', qualifier_fact_ids=['limits']),
                      fact('service_scope','Two to three use a five-seat car. Solo vehicle unknown.',
                           id='limits',scope={'product_ids':['car']})])
    winter=route('winter',[fact('group_terms','Two to six guests'),
                           fact('service_scope','No departure confirmed. Check date and seats.')])
    rail=route('rail',[fact('included','Hotel, transfers and train'),
                       fact('service_scope','No itemised costs.')], supplier_id='s',offer_ids=['rail-1'])
    walk=route('walk',[fact('travel_pace','Scheduled breaks'),
                       fact('service_scope','Personal accessibility unassessed.')])
    price=CatalogPrice(id='rail-1', product_id='rail', supplier_id='s', audience='customer', kind='retail',
                       amount='8280', unit='person', valid_from=date(2027,3,2), valid_until=date(2027,3,2),
                       party_min=1, party_max=6, group_type='shared', evidence=SOURCE, status='approved')
    return CatalogService(Catalog(entities=[car,winter,rail,walk],prices=[price]),
                          today=date(2026,12,16),mode='sales')


def test_product_specific_bounds_follow_focused_read_compare_and_recommendation(service):
    found=service.search('', ['route'], [], {}, {})
    limits={m['entity']['id']:m['planning_conditions']['service_scope'] for m in found['matches']}
    assert 'Solo vehicle unknown' in limits['car'][0]['value']
    assert limits['car'][0]['scope']['product_ids']==['car']
    assert limits['car'][0]['evidence'][0]['source_id']=='review'
    selected=service.read(['car'],['included'])['items'][0]
    assert selected['service_scope']==limits['car']
    assert [f['key'] for f in selected['facts']]==['included']
    scopes=service.read(['walk'],['service_scope'])['items'][0]
    assert 'service_scope' not in scopes and scopes['facts'][0]['key']=='service_scope'
    card=service.present(['car'],{},'recommendation',['included'])['cards'][0]
    assert card['details']['included']['items'][0]['qualifying_facts']==selected['facts'][0]['qualifying_facts']
    result=service.compare(['car','walk'],['itinerary'])
    assert [option['service_scope'] for option in result['options']]==[limits['car'],limits['walk']]
    request=compact_tool_history([{'role':'tool','content':json.dumps(result)}])
    assert 'Personal accessibility unassessed' in request[0]['content']


@pytest.mark.parametrize('party',[(3,0,'shared'), (3,None,None), (None,None,None)])
def test_unpriced_departure_is_never_confirmed_by_headcount(service,party):
    q=service.quote('winter','2027-01-28',*party)
    assert q['quote_kind']=='unpriced' and q['requires_confirmation']
    assert not q['availability']['confirmed_departures'] and not q['booking']
    assert 'No departure confirmed' in q['service_scope'][0]['value']


@pytest.mark.parametrize('children',[0,None])
def test_inclusions_and_a_fare_cannot_document_a_cost_breakdown(service,children):
    q=service.quote('rail','2027-03-02',2,children,'shared')
    assert (q['offers'] or q['conditional_offers'])[0]['amount']=='8280'
    assert q['fare_coverage']['included']['facts'][0]['value']=='Hotel, transfers and train'
    assert q['service_scope'][0]['value']=='No itemised costs.'
    assert not q['availability']['confirmed_departures']


def test_no_return_label_inference_across_unknown_nights():
    def sequence(*labels):
        rows=[dict(day=day,overnight=dict(state='known' if label else 'unknown',value=label))
              for day,label in enumerate(labels,1)]
        return overnight_sequence(rows,len(rows))
    seq=sequence('A','B','A','C','C','C','D','E','D','C',None)
    assert seq['same_label_after_gap_nights']==[[1,3],[7,9],[6,10]]
    assert 'same_label_after_gap_nights' not in sequence('A','A',None,'A',None)


@pytest.mark.parametrize('change',[{'audience':'internal'}, {'status':'retired'},
    {'valid_until':date(2026,12,10)}, {'scope':{'service_modes':['other']}}])
def test_hidden_boundaries_stay_out_of_public_views(change):
    item=route('r',[fact('service_scope','HIDDEN',**change)])
    svc=CatalogService(Catalog(entities=[item,route('other',[])]),today=date(2026,12,16),mode='sales')
    views=[svc.search('', ['route'], [], {}, {}),svc.read(['r'],['included']),
           svc.compare(['r','other'],['duration_days']),svc.quote('r',None,None,None,None)]
    assert 'HIDDEN' not in str(views)


@pytest.mark.parametrize('scope', [{'product_ids':['d1']}, {'supplier_ids':['restricted']}])
def test_market_read_scope_applies_before_aggregating_nights_and_activities(scope):
    from beta.advisor_context import attach_itinerary_anchors
    from beta.scoped_rules import permission_denied

    def known(value):
        return dict(value=value, state='known', evidence=SOURCE)

    days=[Entity(id=key,kind='module',names={'en':key},source_version='1',evidence=SOURCE,
                 supplier_id='restricted' if key=='d1' else 'other',status='approved')
          for key in ('d1','d2','d3')]
    first=days[0].model_copy(update={'facts':[fact('activities','restricted excursion'),
                                               fact('activity_labels',['restricted stop'])]})
    days[0]=Entity.model_validate({**first.model_dump(), 'overnight':known('restricted lodge')})
    days[1]=Entity.model_validate({**days[1].model_dump(), 'overnight':known('open lodge')})
    trips=[route(name,[],module_ids=['d1','d2','d3'],duration_days=known(3)) for name in ('a','b')]
    rule=dict(id='deny',kind='permission',key='tool:read_catalog',value=False,
              scope=dict(**scope,service_modes=['sales']),status='approved',audience='internal',
              evidence=SOURCE)
    graph=Catalog(entities=trips+days,rules=[rule])
    snapshot={'catalog':graph.model_dump(mode='json'),'rules':[rule]}
    assert permission_denied(snapshot,'read_catalog',['d1'],'sales')
    assert not permission_denied(snapshot,'read_catalog',['a'],'sales')
    service=CatalogService(graph,mode='sales')
    itinerary=service.read(['a'])['items'][0]['itinerary']
    assert [d['day'] for d in itinerary['days']]==[1,2,3]
    assert itinerary['days'][0]['state']=='unknown'
    assert itinerary['days'][1]['overnight']['value']=='open lodge'
    assert itinerary['overnight_sequence']['unknown_overnight_after_days']==[1]
    product={}
    attach_itinerary_anchors(product,itinerary)
    assert 'night_labels' not in product['overnight_sequence']
    for view in (itinerary,service.compare(['a','b'],['itinerary']),
                 service.read(['a'],dimensions=['route_outline']),product):
        assert all(secret not in str(view) for secret in ('restricted lodge','restricted excursion','restricted stop'))
    other=CatalogService(graph,mode='platform').itinerary('a')
    assert other['days'][0]['overnight']['value']=='restricted lodge'
    assert other['overnight_sequence']['status']=='success'
