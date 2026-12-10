"""Staged Flash trials under the Dec10 grant. No channel sends or default switch."""
import argparse
import asyncio
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts import causal_replay_20261209 as replay
from scripts.rehearsal_environment import environment
from beta.catalog import Catalog
from beta.catalog_service import CatalogService
from beta.catalog_release import ReceptionConfiguration,compile_catalog_release
from beta.db import Base,Record,Job,factory,put
from beta.budget import reserve
from sqlalchemy import select,text

OUT=ROOT/'private/business-quality-20261210'
SOURCE=ROOT/'private/business-trial-20261210/candidate'
AUTH=ROOT/'private/business-budget-20261210.json'
URL='sqlite:///'+(OUT/'replays.db').as_posix()
read=replay.read
write=replay.write


def configure(ceiling=8):
    environment()
    os.environ['DATABASE_URL']=URL
    profiles=read(OUT/'profiles.json')
    for p in profiles.values():p['cumulative_task_ceiling_cny']=ceiling
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    return factory(URL)[1]


def initialize():
    OUT.mkdir(exist_ok=True)
    if (OUT/'allocation.json').exists():raise ValueError('Existing allocation; no second charge')
    master=environment();auth=read(AUTH)
    with master() as db:start=db.get(Record,'model-budget').payload['reserved_cny']
    if start!=auth['authorization']['spent_at_start']:raise ValueError('Grant start changed; reconcile ledger')
    reservation=reserve({'model':'deepseek-flash-business-quality-allocation',
        'cumulative_task_ceiling_cny':auth['task_stop_at_reserved_cny']},50)
    allocation={'master_reservation_id':reservation,'amount_cny':50,'master_start_cny':start,
        'authorization':str(AUTH),'stages_cny':[8,18,14,10]}
    write(OUT/'allocation.json',allocation)
    profiles=json.loads(os.environ['MODEL_PROFILES'])
    profiles['flash_quality']={**profiles['flash'],'thinking':'enabled','reasoning_effort':'low'}
    for p in profiles.values():p['cumulative_task_ceiling_cny']=8
    write(OUT/'profiles.json',profiles)
    engine,sessions=factory(URL);Base.metadata.create_all(engine)
    with sessions() as db:
        put(db,'budget',{'approved':True,'limit_cny':50,'reserved_cny':0,'authorizations':[allocation]},id='model-budget');db.commit()
    print('Registered isolated CNY50 allocation; stage one ceiling CNY8, no model call.')


def candidate():
    target=OUT/'candidate-v1';target.mkdir(exist_ok=False)
    cfg=read(SOURCE/'configuration.json');graph=read(SOURCE/'catalog.json');changes=[]
    entities={e['id']:e for e in graph['entities']}
    # Explicitly reviewed data migration. These IDs never enter runtime routing.
    for eid in ['au-cn-a10','au-cn-b8','au-cn-l8','au-cn-p11','au-cn-p9','au-cn-w8']:
        entity=entities[eid];before=deepcopy(entity['facts'])
        for fact in entity['facts']:
            if fact['key'] in ('service','price_status'):
                original=deepcopy(fact);original['id']+='-import-audit';original['audience']='internal'
                changes.append({'entity':eid,'original_fact':original})
                if fact['key']=='service':fact['value']='中文导游拼团，最多6人；英文或双语导游需另行核价的包团。'
                else:fact['value']={'state':'quote_required','published_price':None,'reason':'未提供适用团费及单房差表。'}
        entity['facts'].extend(c['original_fact'] for c in changes if c['entity']==eid)
        qualifier={'id':eid+'-market-scope','key':'product_scope','value':{
            'source_market':'Australia Chinese-speaking product reference',
            'guest_origin':'Not established by product choice or language',
            'supplier_acceptance_for_other_markets':'not_confirmed',
            'local_itinerary':'Sourced reference; flight routing must match the actual departure city.'},
            'evidence':deepcopy(entity['evidence']),'status':'approved','audience':'customer'}
        entity['facts'].append(qualifier)
        for fact in entity['facts']:
            if fact['key'] in ('service','route_outline','departure_reference'):
                fact['qualifier_fact_ids']=list(dict.fromkeys([*fact.get('qualifier_fact_ids',[]),qualifier['id']]))
        changes.append({'entity':eid,'before_sha256':hashlib.sha256(json.dumps(before,sort_keys=True).encode()).hexdigest(),
                        'change':'Preserve import audit internally; qualify Australia reference without inventing a nationality or rejecting other guests.'})
    flight=entities['3-s15-q12'];base=next(f for f in flight['facts'] if f['key']=='reviewed_reference')
    q={'id':'3-s15-q12-applicability','key':'product_scope','value':{
        'origin_market':'Australia','scope':'Flight-route examples for departures from Australia; not customer origin evidence.',
        'date_and_connection':'Reference only; city, travel date and live schedules remain necessary for a connection recommendation.',
        'fare_exclusion':'Applies to the referenced Australia offering; inspect the chosen product terms for other products.'},
        'evidence':deepcopy(base['evidence']),'status':'approved','audience':'customer'}
    flight['facts'].append(q);base['qualifier_fact_ids']=[q['id']]
    for eid in ('1-s10-q3','2-s3-q3'):
        entity=entities[eid];parents=[f for f in entity['facts'] if f['key']=='transport_reference']
        q={'id':eid+'-time-coverage','key':'transport_scope','value':{
            'measurement':'Approximate time for the stated transport leg and mode only.',
            'not_measured':['airport/check-in/last-mile transfers','waiting and visiting time','customer arrival/departure constraints'],
            'whole_trip_fit':'not_assessed','mode_substitution':'A rail time is not a car transfer time.'},
            'evidence':deepcopy(parents[0]['evidence']),'status':'approved','audience':'customer'}
        entity['facts'].append(q)
        for fact in parents:fact['qualifier_fact_ids']=[q['id']]
    changes.append({'entities':['3-s15-q12','1-s10-q3','2-s3-q3'],
        'change':'Bind existing source scope to its values via general qualifier references; no new travel facts or prices.'})
    cfg['name']='咨询推进与适用依据 · 分批验收候选 V1'
    cfg['provider']='flash_quality';cfg['policy']['silence_evaluation_enabled']=True
    cfg['policy']['max_output_tokens']=8192
    cfg['skills']['consultation']['instructions']='''Be a helpful travel advisor. Start with the answer or a useful option for the guest's current decision. Use the latest customer message together with what they already told you. Match their language and conversational tone; short chat answers are welcome, while requested schedules and comparisons deserve detail.
Turn inspected facts into useful advice: keep the source's product, market, transport mode and conditions attached to the claim. Product selection does not identify the guest's departure city or passport. A reference can support an idea without proving a confirmed arrangement. Say what needs confirmation only when it changes the advice, without narrating the catalogue, import history or audit.
Choose a practical next step: answer a concern, show relevant material, offer a workable reference direction, or arrange a permitted advisor handoff. When an exact quote needs an advisor, make that help accessible through the contact method instead of repeatedly requesting information that still cannot produce a price. During browsing, help the guest picture the trip before asking booking questions. Respect a detail they said is undecided: move to a useful decision they can make now.
Save explicit customer facts and changes with their message sources. Suggestions remain suggestions. Acknowledge a decision not to travel and give space; a positive consultation need not end in a booking or contact.'''
    cfg['skills']['contact']['instructions']='''The sales goal is useful consultation leading to voluntary advisor contact. Once there is concrete value to continue with—an itinerary to discuss, a tailored comparison, or an unresolved quote—make the continuation easy: explain that benefit and, if not already invited, ask permission to use their preferred contact channel. This is often more useful than another question about undecided dates. Offering future help without an invitation is not the same action; choose the appropriate action deliberately.
Read the actual invitation history and response. After an unanswered invitation keep helping here. If the guest refuses another channel or has already supplied contact details, follow their preference; record explicit preferences using update_communication. New travel questions are not a reset. When the guest asks to share contact or receive materials, assist. A refusal to travel can end naturally without trying to reopen the sale.
Platform mode stays on the platform. English-advisor mode invites only when the guest wants materials/contact; changing language does not change this mode. Describe the next step accurately: a proposed advisor enquiry is not completed external delivery. Keep invitations brief and specific to the conversation.'''
    cfg['skills']['planning']['instructions']='''Help the guest explore a reference arrangement using sourced products and modules. Match their actual day count and interests; identify which choices are ready and which depend on transport or availability. calculate_dates verifies calendar arithmetic; revise_plan/check_plan maintains the proposed plan. Neither confirms bookings.
Read the stated transport mode with its time: a train ride, a drive and a whole door-to-door travel day are different measurements. Compare what is documented before recommending fit; unmeasured visits, transfers and arrival/departure constraints remain open. Offer a tentative route with these dependencies rather than confidently declaring the complete day easy or feasible. If flights are undecided, a useful route outline can come first; ask about interests instead of repeating the flight question.
For local changes preserve the rest and examine linked accommodation, transport, dates and price. Use suitable alternatives and explain the trade-off. A source market is not the guest's origin, and neither language nor product name establishes nationality or holiday entitlement.'''
    cfg['skills']['reengagement']['instructions']='''A due event is a chance to help an unfinished consultation, not a duty to send. Read the last customer response, questions already asked, material shown and contact preferences. Choose a relevant new highlight, a useful comparison, or one easy question the guest can answer now. If a detail is undecided, offer another way forward instead of asking it again. Reuse read_catalog/present for accurate facts and images, with their original scope.
Keep a return lighter than the main consultation: one useful focus usually suffices. Do not repeat the full introduction or make every followup a contact request. If the guest has declined the trip, asked for space, or there is no fresh useful reason, wait. Record explicit no-contact preferences. A channel refusal still permits ordinary help here, but not repeated migration invitations.
If they return, continue their latest question, not a new welcome. The timing policy can arrange an evaluation after an inbound reply; you may schedule a different justified opportunity with schedule_followup. Respect ownership, consent, quiet hours and service mode.'''
    for name in ('sales','au_chinese'):
        cfg['modes'][name]['goal']='Help the guest complete a useful consultation and earn voluntary contact for a specific next step with an advisor. Choose the invitation when useful, respect its response, and keep helping here. Language and market defaults do not determine nationality or origin.'
    graph=Catalog.model_validate(graph).model_dump(mode='json');ReceptionConfiguration.model_validate(cfg)
    service=CatalogService(graph,mode='sales')
    assert service.read(['3-s15-q12'],['reviewed_reference'])['items'][0]['facts'][0]['qualifying_facts']
    assert all('import-audit' not in f['id'] for e in service.entities.values() for f in e['facts'])
    for name,data in [('configuration.json',cfg),('catalog.json',graph),('review.json',{
        'source':str(SOURCE),'source_catalog_hash':hashlib.sha256((SOURCE/'catalog.json').read_bytes()).hexdigest(),
        'scope':'User delegated development review, not production business approval','changes':changes})]:write(target/name,data)
    print('V1 compiled data/method candidate; original facts and audit preserved, no runtime keyword gate.')


def freeze(tag,ceiling):
    sessions=configure(ceiling);target=OUT/tag
    if (target/'manifest.json').exists():return read(target/'manifest.json')
    cfg=read(target/'configuration.json');graph=read(target/'catalog.json')
    snapshot=compile_catalog_release(cfg,graph,trial=True)
    with sessions() as db:
        release=put(db,'release',snapshot,owner=tag);db.commit();rid=release.id
    source=read(ROOT/'private/causal-20261209/manifest.json')
    manifest={'cases':source['cases'],'release_id':rid,'digest':snapshot['digest'],'model_spec':snapshot['model_spec'],
        'scope':'Development cases; current corpus under historical clocks. Not a fresh holdout or natural customer outcome.',
        'files':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [*sorted((ROOT/'beta').glob('*.py')),Path(__file__),target/'configuration.json',target/'catalog.json']}}
    write(target/'manifest.json',manifest)
    profiles=json.loads(os.environ['MODEL_PROFILES']);write(target/'profiles.json',profiles)
    return manifest


async def run(args):
    freeze(args.tag,args.ceiling)
    replay.OUT=OUT/args.tag;replay.URL=URL
    args.arm='B';args.repeat=1
    await replay.run(args)


def settle():
    if (OUT/'settlement.json').exists():raise ValueError('Already settled')
    sessions=configure(50)
    with sessions() as db:
        assert not db.scalar(select(Job.id).where(Job.status=='running').limit(1))
        budget=db.get(Record,'model-budget');spent=float(budget.payload['reserved_cny'])
        costs=[{'id':r.id,**r.payload} for r in db.scalars(select(Record).where(Record.kind=='cost'))]
        budget.payload={**budget.payload,'approved':False};db.commit()
    allocation=read(OUT/'allocation.json');master=environment()
    with master() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        r=db.get(Record,allocation['master_reservation_id']);assert r.payload['status']=='reserved'
        budget=db.get(Record,'model-budget');after=float(budget.payload['reserved_cny'])-50+spent
        budget.payload={**budget.payload,'reserved_cny':after}
        r.payload={**r.payload,'status':'settled_allocation','charged_cny':spent,'child_ledger':str(OUT/'replays.db')};db.commit()
    receipt={'spent_and_reserved_cny':spent,'unresolved':[c for c in costs if c['status'] in ('reserved','completed_reserved')],
             'remaining_this_grant_cny':50-spent,'master_reserved_cny':after}
    write(OUT/'settlement.json',receipt);print(json.dumps(receipt,ensure_ascii=False))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['init','candidate','run','settle'])
    p.add_argument('--tag',default='candidate-v1');p.add_argument('--case',type=int,default=1270)
    p.add_argument('--turns',type=int,default=30);p.add_argument('--ceiling',type=float,default=8)
    a=p.parse_args()
    if a.action=='init':initialize()
    elif a.action=='candidate':candidate()
    elif a.action=='settle':settle()
    else:asyncio.run(run(a))
