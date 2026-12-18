"""Synthetic translations exercise configuration only. No new market or product grants."""
from copy import deepcopy

import pytest
from sqlalchemy import select

from beta.advisor_delivery import visible_contracts
from beta.business_clock import frozen_business_time
from beta.catalog_release import compile_catalog_release, default_configuration, release_tool_contracts
from beta.config import digest
from beta.db import Record, put
from beta.locale_resources import available
from beta.readiness import Probe, inspect_catalog
from scripts.reception_locales import apply_locales
from test_advisor_delivery import agent, env, messages, setup
from test_boundaries import client, env as console_env
from test_catalog_execution import context, execute
from test_introduction import bilingual
from test_reference_prices import graph


def edition(mode='platform', market='fixture'):
    return {
        'name':'日本語', 'source':'synthetic isolated fixture',
        'scope':[{'mode':mode, 'market':market, 'products':['r']}],
        'messages':{
            'duration_days':'{days}日間',
            'invite':'{channel}でご連絡してもよろしいですか？',
            'fare_period':'適用期間 {start} – {end}',
            'fare_dates':'対象日 {dates}',
            'fare_shared':'混載ツアー',
            'fare_reference':'参考例です。',
            'fare_adults':'{group} 大人{size}名の場合、お一人様 {currency} {amount}',
            'fare_total':'旅行代金合計 {currency} {total}',
            'fare_terms':'空席、予約は未確認です。追加料金は別途ご確認ください。',
        },
    }


def fixture():
    cfg=apply_locales(default_configuration('demo'))
    cfg['modes']['platform']['markets']={'fixture':dict(name='Entry A',guidance='Local tone',source='test')}
    cfg['locale_resources']['ja']=edition()
    data=bilingual()
    data['entities'][0]['facts'][0]['value']['ja']='行程の概要'
    image=data['introductions'][0]['items'][0]
    image['material_by_language']['ja']='translated'
    image['caption_by_language']={'ja':'地図'}
    return cfg,data


def use(context,cfg,data):
    snap=compile_catalog_release(cfg,data,trial=True)
    context[1].clear()
    context[1].update(snap)
    with context[0]() as db:
        s=db.get(Record,'session')
        s.payload={**s.payload,'market':'fixture'}
        db.commit()
    return snap


def langs(schemas):
    props=next(s['function']['parameters']['properties'] for s in schemas if s['function']['name']=='present')
    return set(props['display_language']['enum'])


def test_frozen_legacy_edition_and_audience():
    old=compile_catalog_release(default_configuration('demo'),bilingual(),trial=True)
    assert 'locale_resources' not in old['config']
    assert langs(release_tool_contracts(old))=={'zh','en'}
    cfg,data=fixture()
    snap=compile_catalog_release(cfg,data,trial=True)
    assert langs(release_tool_contracts(snap))=={'zh','en','ja'}
    assert langs(visible_contracts(release_tool_contracts(snap),snap['config'],'platform',{}))=={'zh','en'}
    assert langs(release_tool_contracts(old))=={'zh','en'}
    assert available(snap['config'],'ja','platform','fixture',['r'])
    assert not available(snap['config'],'ja','platform','fixture',['different'])
    assert not available(snap['config'],'ja','platform','',['r'])
    assert not available(snap['config'],'ja','sales','fixture',['r'])
    with pytest.raises(ValueError, match='Unreviewed locale'):
        compile_catalog_release(cfg,data)


@pytest.mark.parametrize('bad',['unknown','template','scope','omission','format'])
def test_invalid_locale_entries_block_compilation(bad):
    cfg,data=fixture()
    pack=cfg['locale_resources']['ja']
    if bad=='unknown':
        del cfg['locale_resources']['ja']
    elif bad=='scope':
        pack['scope'][0]['market']='missing'
    else:
        pack['messages']['fare_total']={'template':'{currency} {total.__class__}',
                                        'omission':'{total}','format':'{currency} {total:>999999}'}[bad]
    with pytest.raises(ValueError):
        compile_catalog_release(cfg,data,trial=True)


def test_introduction_requires_explicit_edition_and_preserves_slots(context):
    use(context,*fixture())
    args=dict(kind='introduction',ids=['r'])
    assert execute(context,'present',args,'absent')['missing']==['display_language']
    unavailable=execute(context,'present',{**args,'display_language':'es'},'missing')
    assert unavailable['reason']=='locale_resource_unavailable' and 'items' not in unavailable
    shown=execute(context,'present',{**args,'display_language':'ja'},'intro')
    image,copy=shown['items']
    assert image['material_id']=='translated' and image['reference']['caption']=='地図'
    assert copy['value']=='行程の概要' and shown['complete']
    assert execute(context,'present',{**args,'display_language':'en'},'switch')['already_presented']


@pytest.mark.parametrize('slot',['first','second'])
def test_missing_image_or_copy_does_not_fall_back_or_record(context,tmp_path,slot):
    cfg,data=fixture()
    if slot=='first':
        image=data['introductions'][0]['items'][0]
        del image['material_by_language']['ja'],image['caption_by_language']['ja']
    else:
        del data['entities'][0]['facts'][0]['value']['ja']
    snap=use(context,cfg,data)
    result=execute(context,'present',dict(kind='introduction',ids=['r'],display_language='ja'))
    assert result['missing_items']==[slot] and 'items' not in result
    with context[0]() as db:
        assert not db.scalar(select(Record).where(Record.kind=='presentation'))
    def check(market):
        probe=Probe(language='ja',mode='platform',market=market,as_of='2026-12-18')
        return inspect_catalog(snap,probe,tmp_path)['rows'][0]
    assert check('')['intro']=='locale_scope'
    assert check('fixture')['locale_gaps']==['introduction.'+slot]


def priced():
    return graph(kind='retail',reference_terms=None,valid_from='2027-03-01',
                 valid_until='2027-04-01').model_dump(mode='json')


def test_quote_preview_and_record_use_the_same_computed_amounts(context,tmp_path):
    cfg,_=fixture()
    snap=use(context,cfg,priced())
    params=dict(language='ja',mode='platform',as_of='2026-12-18',departure='2027-03-20')
    denied=inspect_catalog(snap,Probe(**params),tmp_path)['rows'][0]
    assert denied['quote_enabled'] and not denied['presentation_enabled'] and not denied['quote_preview']
    row=inspect_catalog(snap,Probe(**params,market='fixture'),tmp_path)['rows'][0]
    text=row['quote_preview']['localized_text']
    assert all(part in text for part in ('7580','15160','2027-03-20','大人2名','未確認'))
    assert 'PRIVATE' not in text
    with frozen_business_time('2026-12-18T12:00:00+08:00'):
        query=execute(context,'quote',dict(product_id='r',group_type='shared',party_size=2,
                      children=0,departure=params['departure'],query_scope='reference'),'price')
        result=execute(context,'present',dict(kind='quote',quote_source_id='price',display_language='ja'),'shown')
    assert result['localized_text'].endswith(text)
    assert result['quotation']['offers']==query['offers']


def test_missing_fare_wording_is_atomic(context,tmp_path):
    cfg,_=fixture()
    del cfg['locale_resources']['ja']['messages']['fare_adults']
    snap=use(context,cfg,priced())
    with frozen_business_time('2026-12-18T12:00:00+08:00'):
        execute(context,'quote',dict(product_id='r',party_size=2,children=0,group_type='shared',
                departure='2027-03-20',query_scope='reference'),'price')
        result=execute(context,'present',dict(kind='reply',ids=['r'],display_language='ja',
                       quote_source_id='price'),'reply')
    assert result['reason']=='locale_resource_unavailable' and result['missing']==['fare_adults']
    with context[0]() as db:
        assert not db.scalar(select(Record).where(Record.kind=='presentation'))
        assert not db.scalar(select(Record).where(Record.kind=='message',Record.payload['role'].as_string()=='assistant'))
    probe=Probe(language='ja',mode='platform',market='fixture',as_of='2026-12-18',departure='2027-03-20')
    row=inspect_catalog(snap,probe,tmp_path)['rows'][0]
    assert row['locale_gaps']==['quote.fare_adults'] and row['quote_preview'] is None


def test_reviewed_translation_and_invitation_use_existing_channel_and_facts(env):
    cfg,data=setup()
    apply_locales(cfg)
    pack=edition('sales','')
    pack['answers']={'offer':{'text':'対象サービスの条件です。','source_digest':digest(cfg['delivery_choices']['answers']['offer'])}}
    cfg['locale_resources']['ja']=pack
    snap=compile_catalog_release(cfg,data,trial=True)
    active=visible_contracts(release_tool_contracts(snap),snap['config'],'sales',{})
    assert 'ja' in langs(active)
    with env[0]() as db:
        e=agent(db,snap)
        args=dict(kind='reply',ids=['r'],reply_fields=['answer.offer'],display_language='ja',
                  invitation='line',asked_for=['channel'])
        result=e.execute('present',args,'assisted')
        db.commit()
        assert result['status']=='success'
        one,=messages(db)
        assert one.payload['content'].splitlines()==['対象サービスの条件です。','LINEでご連絡してもよろしいですか？']
        assert one.payload['source_receipt']['fields']['answer.offer']['fact_ids']==['limit','detail']
    changed=deepcopy(cfg)
    changed['delivery_choices']['answers']['offer']['text']['en']='Changed'
    with pytest.raises(ValueError,match='Changed source'):
        compile_catalog_release(changed,data,trial=True)


@pytest.mark.parametrize('missing',['answer.offer','invite'])
def test_partial_translation_does_not_send_either_half(env,missing):
    cfg,data=setup()
    apply_locales(cfg)
    pack=edition('sales','')
    if missing=='invite':
        del pack['messages']['invite']
        original=cfg['delivery_choices']['answers']['offer']
        pack['answers']={'offer':dict(text='対象サービスの条件です。',source_digest=digest(original))}
    cfg['locale_resources']['ja']=pack
    snap=compile_catalog_release(cfg,data,trial=True)
    with env[0]() as db:
        args=dict(kind='reply',ids=['r'],reply_fields=['answer.offer'],display_language='ja',
                  invitation='line',asked_for=['channel'])
        result=agent(db,snap).execute('present',args,'incomplete')
        db.commit()
        assert result['missing']==[missing] and not messages(db)
        assert db.scalar(select(Record.id).where(Record.kind=='contact_invitation')) is None


def test_console_and_review_use_exact_frozen_market_and_edition(console_env):
    cfg,data=fixture()
    with console_env[1]() as db:
        catalog=put(db,'catalog',data)
        cfg['catalog_id']=catalog.id
        release=put(db,'release',compile_catalog_release(cfg,data,trial=True))
        db.commit()
    api=client(console_env,'reviewer')
    path='/api/console/catalogs/'+catalog.id
    version,=api.get(path+'/versions').json()
    assert version['languages']['ja']=='日本語'
    assert version['markets']['platform']=={'fixture':'Entry A'}
    session=api.post('/api/sessions',json=dict(release_id=release.id,mode='platform',market='fixture')).json()
    desk='/api/sessions/'+session['id']+'/desk'
    assert api.get(desk).json()['languages']['ja']=='日本語'
    with console_env[1]() as db:
        reply=put(db,'message',dict(role='assistant',content='行程の概要'),owner=session['id'])
        db.commit()
    report=dict(revision=session['revision'],last_message_id=reply.id,route_id='r',
                language='ja',quality='polish',answered='partly',pace='neutral',next_step='',issue='none')
    assert api.post(desk+'/review',json={**report,'language':'fr'}).status_code==422
    assert api.post(desk+'/review',json=report).is_success
    probe=dict(language='ja',mode='platform',as_of='2026-12-18')
    check=path+'/readiness/'+release.id
    assert not api.post(check,json=probe).json()['rows'][0].get('reviews')
    assert api.post(check,json={**probe,'market':'fixture'}).json()['rows'][0]['reviews'][0]['grade']=='polish'
    assert api.post(check,json={**probe,'market':'wrong'}).status_code==422
    assert api.post(check,json={**probe,'language':'fr'}).status_code==422


def test_hidden_product_binding_checked_even_without_explicit_ids(context):
    cfg,_=fixture()
    data=priced()
    other=deepcopy(data['entities'][0])
    other.update(id='different',offer_ids=[])
    data['entities'].append(other)
    cfg['locale_resources']['ja']['scope'][0]['products']=['different']
    use(context,cfg,data)
    with frozen_business_time('2026-12-18T12:00:00+08:00'):
        quote=execute(context,'quote',dict(product_id='r',party_size=2,children=0,group_type='shared',
                      departure='2027-03-20',query_scope='reference'),'price')
        assert quote['offers'][0]['total']=='15160'
        result=execute(context,'present',dict(kind='quote',quote_source_id='price',display_language='ja'),'display')
        assert result['missing']==['locale_scope'] and 'quotation' not in result
    with context[0]() as db:
        assert not db.scalar(select(Record).where(Record.kind=='presentation'))
