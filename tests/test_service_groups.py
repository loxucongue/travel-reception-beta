from copy import deepcopy

import pytest

from beta.advisor_delivery import visible_contracts
from beta.catalog_release import compile_catalog_release, release_tool_contracts
from beta.catalog_service import CatalogService
from beta.db import Job, Record
from beta.context import visible_product_receipts
from beta.service_groups import advise_groups, basis, menu, show
from beta.turn_brief import tool_menu, decode_action
from test_advisor_execution_receipts import env
from test_advisor_service import trial, agent, records
from test_introduction import E


def draft():
    existing = trial()
    cfg, graph = existing['config'], existing['catalog']
    product = next(row for row in graph['entities'] if row['id']=='r')
    for key in ['a','b']:
        mid = 'image_'+key
        product['material_ids'].append(mid)
        graph['materials'].append(dict(id=mid,sha256=key*64,status='approved',caption=key,
            entity_ids=['r'],blob_path='irrelevant',mime_type='image/jpeg',evidence=[E],
            usage_permission=dict(state='known',value=True,evidence=[E]),
            location=dict(state='known',value='Tibet',evidence=[E])))
    group=dict(product_id='r',scene='Private group',source='trial',mode='sales',markets=[''],
        passages=[dict(material_id='image_'+key,fact_ids=[key],text=dict(zh_hant='文字'+key,en='Word '+key))
                  for key in ['a','b']])
    group['basis']=basis(CatalogService(graph,mode='sales'),group)
    cfg['service_groups']={'service_example':group}
    return cfg,graph


def test_service_groups_use_ordinary_tool_menu_and_produce_ordered_receipts(env):
    snap = compile_catalog_release(*draft(),trial=True)
    cfg = snap['config']
    offered=tool_menu(visible_contracts(release_tool_contracts(snap),cfg,'sales',{}),cfg,{})
    task=dict(progress={'trigger':'guest_message'},turn_task={})
    advise_groups(snap,'sales',{},dict(current_product_evidence={'products':[dict(id='r')]}),task)
    options=task['turn_task']['service_groups']['by_product']['r']
    assert list(options)==['service_example']
    ref=options['service_example']['reviewed_reference']
    original=cfg['service_groups']['service_example']['passages']
    assert ref['captions']==[item['text'][ref['locale']] for item in original]
    assert not options['service_example'].get('already_displayed')
    assert not menu(snap,'r','platform','') and not menu(snap,'r','sales','tw') and not menu(snap,'route','sales','')
    name,args,err=decode_action('show_detail',dict(product_id='r',section='service_example',
                                                  display_language='zh',chinese_script='Hant'),offered,cfg)
    assert not err
    with env[0]() as db:
        act = agent(db,snap)
        item = act.execute(name,args,'first')
        assert item['status']=='success' and item['detail']['fact_ids']==['a','b']
        assert item['cards'][0]['display_items']==[
            dict(kind='material',material_id='image_a'),dict(kind='text',value='文字a'),
            dict(kind='material',material_id='image_b'),dict(kind='text',value='文字b')]
        assert act.execute(name,args,'second')['already_presented']
        assert len(records(db,'presentation'))==1 and not records(db,'contact_invitation')
        assert act.execute(name,dict(args,chinese_script='Hans'),'wrong')['status']=='insufficient_data'
        session=db.get(Record,'s')
        receipts=visible_product_receipts(db,session)
        assert receipts['products']['r']['service_groups']=={'service_example'}
        follow=dict(progress={'trigger':'guest_message'})
        advise_groups(snap,'sales',{'active_release_id':'r','_display_receipts':receipts},
                      {'current_product_evidence':{'products':[{'id':'r'}]}},follow)
        assert follow['turn_task']['service_groups']['by_product']['r']['service_example']['already_displayed']
        session.payload = {**session.payload,'market':'tw'}
        db.flush()
        assert act.execute(name,args,'market')['status']=='not_applicable'
        assert len(records(db,'presentation'))==1


@pytest.mark.parametrize('change',['copy','fact','image','unrelated','language','scope'])
def test_service_groups_reject_changed_sources_and_scope(change):
    cfg, graph = draft()
    g=cfg['service_groups']['service_example']
    if change=='copy':
        g['passages'][0]['text']['en']='Unapproved'
    elif change=='fact':
        next(f for f in graph['entities'][0]['facts'] if f['id']=='a')['value']='Other'
    elif change=='image':
        graph['materials'][-1]['sha256']='e'*64
    elif change=='unrelated':
        g['passages'][0]['material_id']='unknown'
    elif change=='language':
        del g['passages'][0]['text']['en']
    elif change=='scope':
        g['markets']=['other']
    with pytest.raises(ValueError):
        compile_catalog_release(cfg,graph,trial=True)


def test_timer_does_not_offer_or_execute_service_groups(env):
    snap=compile_catalog_release(*draft(),trial=True)
    focus={'turn_task':{},'progress':{'trigger':'scheduled_review'}}
    advise_groups(snap,'sales',{},dict(current_product_evidence={'products':[dict(id='r')]}),focus)
    assert not focus['turn_task']
    with env[0]() as db:
        db.get(Job,'j').kind='followup'
        result=agent(db,snap).execute('present',dict(kind='recommendation',ids=['r'],detail_key='service_example',
                                                     display_language='en'),'timer')
        assert result['status']=='not_applicable' and not records(db,'presentation')


def test_service_groups_cannot_be_cross_bound_to_another_route():
    snap=compile_catalog_release(*draft(),trial=True)
    group=snap['config']['service_groups']['service_example']
    svc=CatalogService(snap['catalog'],mode='sales')
    denied=show(svc,'route','en','service_example',group,'',None)
    assert denied['status']=='not_applicable' and not denied['displayed']
    copied=deepcopy(group)
    copied['passages'][0]['text']['en']='Not the approved caption'
    assert show(svc,'r','en','service_example',copied,'',None)['status']=='insufficient_data'


@pytest.mark.parametrize('other_locale, alternate', [
    ('zh_hans', {'display_language':'zh','chinese_script':'Hans'}),
    ('en', {'display_language':'en'}),
])
def test_group_locale_change_is_not_a_second_display_until_guest_responds(env,other_locale,alternate):
    from beta.customer_events import receive_customer
    from beta.catalog_execution import CatalogExecutor

    cfg, graph=draft()
    group=cfg['service_groups']['service_example']
    for block in group['passages']:
        block['text']['zh_hans']='简体'+block['text']['zh_hant']
    group['basis']=basis(CatalogService(graph,mode='sales'),group)
    snapshot=compile_catalog_release(cfg,graph,trial=True)
    common=dict(kind='recommendation',ids=['r'],detail_key='service_example')
    with env[0]() as db:
        act=agent(db,snapshot)
        first=act.execute('present',dict(common,display_language='zh',chinese_script='Hant'),'initial')
        assert first['detail']['locale']=='zh_hant'
        duplicate=act.execute('present',{**common,**alternate},'duplicate')
        assert duplicate['status']=='not_applicable' and duplicate['already_presented']
        assert duplicate['previous_locale']=='zh_hant' and duplicate['displayed'] is False
        assert not duplicate['cards'] and 'presentation_id' not in duplicate
        assert len(records(db,'presentation'))==1
        session=db.get(Record,'s')
        request='换成简体给我看看' if other_locale=='zh_hans' else 'Please show it in English'
        receive_customer(db,session,request,'2026-12-19T04:00:00Z')
        db.flush()
        assert act.execute('present',{**common,**alternate},'stale')['status']=='not_applicable'
        fresh=CatalogExecutor(db,session,snapshot,session.revision)
        shown=fresh.execute('present',{**common,**alternate},'requested')
        assert shown['detail']['locale']==other_locale
        assert len(records(db,'presentation'))==2
