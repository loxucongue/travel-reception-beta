"""Evidence routing and rehearsal isolation. Never use customer text as a trigger."""
from copy import deepcopy
import json
import pytest

from beta.catalog_release import compile_catalog_release
from beta.catalog_runtime import system_text, system_context, update_method_scope
from beta.advisor_dialogue import service_visuals
from beta.context import visible_product_receipts
from beta.db import put
from test_advisor_dialogue import config, situation, requested
from test_introduction import catalog
from test_boundaries import client, env
from test_advisor_coaching import teaching
from scripts.advisor_transfer import WORK


def setup():
    cfg = config()
    graph = catalog()
    graph['introductions'][0]['service_modes'] = ['sales']
    cfg['modes']['sales']['markets'] = {
        'tw':dict(name='Taiwan',guidance='explicit-entry-style',source='editorial-private')}
    base = next(e for e in cfg['advisor_examples'] if e['occasion']=='quoted')
    cfg['advisor_examples'] += [
        dict(base,market='tw',situation='market-test'),
        dict(base,product_ids=['r'],situation='queried-test',
             after_fields=['dates'],after_dimensions=['intro'])]
    return cfg, graph


def test_market_checked_on_session_creation_and_not_guessed_from_language(env):
    snap = compile_catalog_release(*setup(), trial=True)
    with env[1].begin() as db:
        release = put(db,'release',snap)
        rid = release.id
    c = client(env)
    def start(mode,market):
        return c.post('/api/sessions',json=dict(mode=mode,release_id=rid,market=market))
    assert start('platform','tw').status_code == start('sales','unknown').status_code == 422
    assert start('sales','tw').json()['data']['market']=='tw'
    assert 'market' not in start('sales','').json()['data']
    assert 'explicit-entry-style' not in system_text(snap,'sales',situation('繁體字'))
    body = system_text(snap,'sales',{**situation('English please'),'market':'tw'})
    assert 'market-test' in body and 'explicit-entry-style' in body and 'editorial-private' not in body
    with pytest.raises(ValueError):
        system_text(snap,'platform',{**situation(),'market':'tw'})


@pytest.mark.parametrize('addition',[dict(product_ids=['unknown']),dict(market='unknown'),
    dict(after_fields=['free_text']),dict(product_ids=['r']),dict(after_dimensions=['intro'])])
def test_invalid_example_selectors_fail_closed(addition):
    cfg, graph = setup()
    cfg['advisor_examples'].append({**cfg['advisor_examples'][-2],'market':'',**addition})
    with pytest.raises(ValueError):
        compile_catalog_release(cfg,graph,trial=True)


def test_example_is_relevant_to_a_current_query_or_recorded_update_only():
    snap = compile_catalog_release(*setup(), trial=True)
    ctx = dict(**situation('intro dates'), market='tw', method_entity_ids=[])
    assert 'market-test' in system_text(snap,'sales',ctx)
    for status in ('insufficient_data','not_applicable'):
        update_method_scope(ctx,'read_catalog',dict(ids=['r'],dimensions=['intro']),dict(status=status))
        assert 'queried-test' not in system_text(snap,'sales',ctx)
    update_method_scope(ctx,'read_catalog',dict(ids=['r'],dimensions=['intro']),dict(status='success'))
    before = deepcopy(ctx)
    text = system_text(snap,'sales',ctx)
    assert 'queried-test' in text and 'market-test' not in text and '_example_reads' not in text
    assert ctx==before
    update_method_scope(ctx,'update_trip',dict(field='selected_route',state='known',value='r'),dict(status='success'))
    assert 'queried-test' not in system_text(snap,'sales',ctx)
    ctx['current_turn_actions'] = [dict(tool='update_trip',arguments=dict(field='dates',state='inferred'))]
    assert 'queried-test' not in system_text(snap,'sales',ctx)
    ctx['current_turn_actions'][0]['arguments']['state']='known'
    assert 'queried-test' in system_text(snap,'sales',ctx)
    explicit=requested(snap,situation())
    assert 'queried-test' not in system_text(snap,'sales',explicit)
    explicit['current_turn_actions']+=ctx['current_turn_actions']
    assert 'queried-test' in system_text(snap,'sales',explicit)
    assert 'queried-test' not in system_text(snap,'sales',{**ctx,'recorded_contact_invitations':[{'source_revision':1}]})


def test_only_a_common_region_can_carry_discovery_methods():
    ctx = dict(method_entity_ids=[])
    def search(*destinations):
        update_method_scope(ctx,'search_catalog',{},dict(status='success',
            matches=[dict(destination_ids=[dest]) for dest in destinations]))
    search('a','a')
    assert ctx['_search_region']=='a' and not ctx['method_entity_ids']
    search('a','b')
    assert '_search_region' not in ctx
    search('b')
    search()
    assert ctx==dict(method_entity_ids=[])


def test_prior_visuals_are_pinned_to_session_release_and_product(env):
    with env[1].begin() as db:
        session=put(db,'session',dict(release_id='current'))
        def add(data,release='current',owner=session.id):
            put(db,'presentation',dict(data,release_id=release),owner=owner)
        add(dict(kind='introduction',product_id='r',items=[{'material_id':'seen'}]))
        add(dict(kind='recommendation',cards=[dict(id='other',material_ids=['other-stay'])]))
        add(dict(kind='quote',product_id='r'),'old')
        add(dict(kind='quote',product_id='r'),owner='different')
        db.flush()
        receipts=visible_product_receipts(db,session)
        assert receipts['products']=={'r':{'images':{'seen'}},'other':{'images':{'other-stay'}}}
        add(dict(kind='quote',product_id='r'))
        db.flush()
        receipts=visible_product_receipts(db,session)
    snap=compile_catalog_release(*setup(),trial=True)
    snap['catalog']['materials']=[dict(id=k,sha256=h,status='approved',caption=k,
        usage_permission={'state':'known','value':True}) for k,h in [('seen','a'),('stay','a'),('bus','b')]]
    snap['catalog']['introductions'][0]['items']=[dict(reference_id='stay',image_role='stay'),
                                                 dict(reference_id='bus',image_role='vehicle')]
    ctx=dict(conversation_focus={'progress':{'trigger':'guest_message'}},active_release_id='current',
        current_turn_actions=[{'tool':'quote'}],current_product_evidence=dict(products=[
            dict(id='r',kind='route',relationships=['inspected_this_turn'])]))
    for changes in (dict(active_release_id='old'),dict(human_control=True),
                    dict(current_turn_actions=[]),dict(current_product_evidence=dict(omitted=1))):
        service_visuals(snap,'sales',{**ctx,**changes},receipts)
        assert 'service_pictures' not in ctx['conversation_focus']
    service_visuals(snap,'sales',ctx,receipts)
    pictures=ctx['conversation_focus']['service_pictures']
    assert pictures['quoted_before']
    assert [(i['topic'],i['picture_shown']) for i in pictures['items']]==[('vehicle',False),('stay',True)]


@pytest.fixture(scope='module')
def transfer_candidate():
    if not (WORK/'candidate.json').exists():
        pytest.skip('Private rehearsal evidence not present')
    from scripts.advisor_transfer import build
    result=json.loads((WORK/'candidate.json').read_text('utf8'))
    assert result==build()
    return result


@pytest.mark.parametrize('index',range(40))
def test_every_example_survives_automatic_and_explicit_serialization(transfer_candidate,index):
    snap=transfer_candidate
    examples=snap['config']['advisor_examples']
    assert len(examples)==40
    example=examples[index]
    when=example['occasion']
    mode=example['mode']
    # To prove reachability of the fallback, use a route without a more
    # specific case for the same phase. Test overlap separately, below.
    default='en-b8' if mode=='en_advisor' else ('au-cn-p11' if when=='pending' else 'au-cn-b8')
    route=(example.get('product_ids') or [default])[0]
    ctx=situation('context only',timed=when=='scheduled')
    ctx['trip']['discussing_routes']=[route]
    if example.get('market'):
        ctx['market']=example['market']
    if when in ('quoted','introduced'):
        pkg,=[v for v in snap['catalog']['introductions'] if v['status']=='approved'
              and v['product_id']==route and (not v['service_modes'] or mode in v['service_modes'])]
        n=len(pkg['items'])
        ctx['recorded_introductions'][0].update(product_id=route,package_id=pkg['id'],
            package_version=pkg['version'],total_items=n,next_item_index=n)
    else:
        ctx.pop('recorded_introductions')
    if when in ('quoted','quote_only'):
        ctx['recent_quote_displays'][0]['product_id']=route
    else:
        ctx.pop('recent_quote_displays')
    if when=='pricing':
        ctx['current_turn_actions']=[dict(tool='quote',arguments={'product_id':route})]
    if when=='local' and mode=='sales':
        ctx['recorded_contact_invitations']=[{'source_revision':2}]
    if when=='pending':
        ctx['unfinished_help']=[dict(task_id='pending',status='pending',source_id='guest')]
    if example.get('after_fields') or example.get('after_dimensions'):
        assert example['situation'] not in system_text(snap,mode,ctx)
        for field in example.get('after_fields',[]):
            copy=deepcopy(ctx)
            copy.setdefault('current_turn_actions',[]).append(
                dict(tool='update_trip',arguments=dict(field=field,state='known')))
            teaching(snap,copy,example)
        for dim in example.get('after_dimensions',[]):
            copy=deepcopy(ctx)
            copy['method_entity_ids']=[]
            update_method_scope(copy,'read_catalog',dict(ids=[route],dimensions=[dim]),dict(status='success'))
            teaching(snap,copy,example)
    else:
        teaching(snap,ctx,example)


def test_fare_links_preserve_all_prices_and_qualification_sources(transfer_candidate):
    from scripts.advisor_transfer import LINKS, SOURCE, read
    snap=transfer_candidate
    old=read(SOURCE/'candidate.json')
    for key in set(old['catalog'])-{'rules','entities'}:
        assert snap['catalog'][key]==old['catalog'][key]
    for link in read(LINKS):
        def item(ver):
            e,=[v for v in ver['catalog']['entities'] if v['id']==link['product']]
            return next(f for f in e['facts'] if f['id']==link['included'])
        orig=item(old)
        current=item(snap)
        assert current['value']==orig['value'].replace(link['fragment'],link['qualified'])
        assert current['qualifier_fact_ids']==orig['qualifier_fact_ids']
        assert all(e in current['evidence'] for e in orig['evidence'])
        assert any(e['source_id']==LINKS.name and e['pointer']==link['product'] for e in current['evidence'])


def test_tw_and_product_specific_overlap_uses_the_new_evidence(transfer_candidate):
    snap=transfer_candidate
    route='au-cn-p11'
    ctx=situation('朋友')
    ctx.update(market='tw',method_entity_ids=[],current_turn_actions=[
        dict(tool='update_trip',arguments=dict(field='dates',state='known'))])
    ctx['trip']['discussing_routes']=[route]
    ctx.pop('recent_quote_displays')
    pack,=[p for p in snap['catalog']['introductions'] if p['status']=='approved'
          and p['product_id']==route and 'sales' in p['service_modes']]
    n=len(pack['items'])
    ctx['recorded_introductions'][0].update(product_id=route,package_id=pack['id'],
        package_version=pack['version'],total_items=n,next_item_index=n)
    def active():
        methods,_=system_context(snap,'sales',ctx)
        hit,=[m['coaching_example']['if_relevant'] for m in methods if 'coaching_example' in m]
        return next(e for e in snap['config']['advisor_examples'] if e['situation']==hit)
    assert active()['market']=='tw'
    update_method_scope(ctx,'read_catalog',dict(ids=[route],dimensions=['excluded']),dict(status='success'))
    assert active()['product_ids']==[route]
