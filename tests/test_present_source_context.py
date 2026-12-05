"""Displayed facts must remain available without endorsing generated reasons."""
from copy import deepcopy
from beta.business_clock import business_now, frozen_business_time
from beta.context import source_context
from beta.db import put
from test_boundaries import env


def saved(db, result, *, arguments=None, release='fixed', owner='s'):
    return put(db, 'tool', {'name':'present', 'arguments':arguments or {'ids':['route'], 'kind':'introduction'},
        'release_digest':release, 'result':{'status':'success',
            'source_as_of':business_now().date().isoformat(), **result}}, owner=owner)


def test_completed_and_partial_display_facts_survive_without_representing(env):
    with env[1]() as db:
        first=saved(db, {'kind':'introduction','product_id':'route','start_item_index':0,
            'next_item_index':1,'complete':False,'items':[{'id':'hotel','kind':'text',
                'value':'Named hotel, subject to availability','evidence':[{'source_id':'supplier','pointer':'/hotel'}]}]})
        second=saved(db, {'kind':'introduction','product_id':'route','start_item_index':1,
            'next_item_index':2,'complete':True,'items':[{'id':'meal','kind':'text',
                'value':'Breakfast included','evidence':[{'source_id':'supplier','pointer':'/meals'}]}]})
        saved(db, {'kind':'introduction','already_presented':True,'items':[]})
        context=source_context(db,'s',{'digest':'fixed'})
        sources=context['sources']
        assert {e['source_call_id'] for e in sources}=={first.id,second.id}
        assert {i['id'] for e in sources for i in e['result']['items']}=={'hotel','meal'}
        # Capacity omission gives a factual read, never a new display request.
        small=source_context(db,'s',{'digest':'fixed'},max_chars=1)
        assert not small['sources']
        assert all(e['reload']['tool']=='read_catalog' for e in small['omitted_reload_if_needed'])


def test_card_reason_does_not_become_factual_context_and_original_is_preserved(env):
    result={'kind':'recommendation','cards':[{'id':'route','names':{'en':'Route'},
        'reason':'Guaranteed room upgrade', 'details':{'hotel':{'state':'documented','items':[
            {'value':'Room upgrade unconfirmed','evidence':[{'source_id':'supplier'}]}]}},
        'field_provenance':{'reason':{'origin':'model_argument','verified':False}}}]}
    with env[1]() as db:
        record=saved(db, result, arguments={'ids':['route'],'kind':'recommendation',
                     'reasons':{'route':'Guaranteed room upgrade'}})
        before=deepcopy(record.payload)
        context=source_context(db,'s',{'digest':'fixed'})
        assert len(context['sources'])==1
        entry=context['sources'][0]
        assert 'reason' not in entry['result']['cards'][0]
        assert 'reasons' not in entry['arguments']
        assert entry['result']['cards'][0]['details']==result['cards'][0]['details']
        assert record.payload==before


def test_old_date_release_failed_and_other_customer_display_are_not_current_facts(env):
    with frozen_business_time('2026-11-28T12:00:00+08:00'), env[1]() as db:
        result={'kind':'introduction','product_id':'route','items':[{'id':'a','kind':'text','value':'Old fact'}]}
        old=saved(db,result)
        saved(db,result,release='other');saved(db,result,owner='other')
        saved(db,{**result,'status':'insufficient_data'})
        with frozen_business_time('2026-11-29T12:00:00+08:00'):
            context=source_context(db,'s',{'digest':'fixed'})
        assert not context['sources']
        assert {e['source_call_id'] for e in context['omitted_reload_if_needed']}=={old.id}
