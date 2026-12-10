"""A bounded business-oriented candidate; no default switch or external sends."""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import causal_replay_20261209 as replay
from scripts.rehearsal_environment import environment
from beta.catalog import Catalog
from beta.catalog_release import ReceptionConfiguration, compile_catalog_release
from beta.db import Base, Record, factory, put

OUT = ROOT/'private/business-trial-20261210'
SOURCE = ROOT/'private/causal-20261209/candidate-qualified'
replay.OUT = OUT
replay.URL = 'sqlite:///'+(OUT/'replays.db').as_posix()


def prepare():
    OUT.mkdir(exist_ok=True)
    candidate = OUT/'candidate'
    candidate.mkdir(exist_ok=False)
    cfg = replay.read(SOURCE/'configuration.json')
    cfg['name'] = '业务接待与有价值触达 · 人工演练候选'
    cfg['skills']['consultation']['instructions'] = '''Help the guest with the decision they are making now. Browsing deserves useful ideas and applicable reference information; arranging a trip needs the particular details that change the arrangement. Answer first, follow their pace, and leave details open when they are not needed yet.
Use inspected product facts, preserve their conditions and distinguish a tentative proposal from an agreed arrangement. A household description does not establish ages, room occupancy or departure dates. Correct consequential unsupported earlier advice; do not recite storage gaps to the guest.
Build on what has already been explained or displayed. Give a useful answer and a natural next step when appropriate, rather than repeating the whole itinerary or running a questionnaire. The guest's language and personal style guide expression; market guidance is a starting preference, not evidence of nationality or personality. Contact and reengagement methods describe the available ways to continue.'''
    cfg['skills']['contact']['instructions'] = '''When the service mode allows, earn permission to continue with a specific benefit from this conversation: a shareable itinerary, relevant comparisons, or an unresolved tailored quote. First help with the actual question. Considering or discussing with family can be a good opportunity; missing booking details need not delay a useful invitation.
Read earlier invitations and the guest's response. If an invitation is unanswered, keep helping here rather than repeating it. If they decline another platform or have supplied contact details, respect that. Record explicit communication preferences with update_communication. Guest-led contact requests can reopen the topic. English-advisor mode follows its guest-led approach and platform mode has no unsolicited migration.
When details are offered, acknowledge them and use the permitted handoff if appropriate. A rehearsal record is not an external message or a completed advisor contact. A useful consultation can succeed even if the guest elects not to share details.'''
    cfg['skills']['reengagement'] = {
        'summary':'Continue an unfinished consultation after silence with relevant new value, a light question, or a deliberate wait.',
        'instructions':'''During a useful unfinished consultation, consider schedule_followup when a later return could help. Choose its timing and purpose under the available policy; do not schedule merely to fill a quota. A scheduled task is permission to reconsider later, not a promise to send.
At a due event, read the latest conversation, expressed concerns and already presented material. Choose one worthwhile continuation: an unseen relevant highlight or image, a concrete comparison, an answer to a concern, or a low-effort question. Use read_catalog/present for sourced material. Do not replay the full introduction or use every return to ask for contact details. A brief friendly message can be appropriate; if there is no useful reason or the guest needs space, use wait.
Respect explicit stop requests, new messages, human ownership and the configured service mode. A refusal to switch channels is not automatically a refusal of all on-platform help. Local policy time is not proof of the guest's timezone. Never infer nationality, time zone or consent from language. If they reply, continue from that reply and existing history; do not restart as a new customer.''',
        'activate_on':[]}
    cfg['skill_requirements']['reengagement']=['schedule_followup','wait','read_catalog','present']
    for name,mode in cfg['modes'].items():
        mode['core_skills']=list(dict.fromkeys([*mode['core_skills'],'reengagement']))
        mode['response_style']='Adapt to the guest current language, level of formality and message length. Prefer natural short chat replies after cards; expand for requested detail. Market preferences are defaults, not stereotypes. Keep material conditions clear without repeating them every turn.'
        if name=='sales':
            mode['response_style']+=' For Traditional-Chinese conversations, a gentle conversational tone and occasional natural particles or symbols are welcome; follow the individual, without a required phrase or emoji count.'
        elif name=='au_chinese':
            mode['response_style']+=' Start in simplified Chinese for this configured market, then follow the guest. Australian context does not establish passport or nationality.'
        elif name=='en_advisor':
            mode['response_style']+=' In English, be clear and approachable; adapt formality to the individual instead of assuming one style for all European or other English-speaking guests.'
    ReceptionConfiguration.model_validate(cfg)
    graph=Catalog.model_validate(replay.read(SOURCE/'catalog.json'))
    replay.write(candidate/'configuration.json',cfg)
    (candidate/'catalog.json').write_bytes((SOURCE/'catalog.json').read_bytes())
    replay.write(candidate/'review.json',{'source':str(SOURCE),'facts_unchanged':True,
        'source_sha256':hashlib.sha256((SOURCE/'catalog.json').read_bytes()).hexdigest(),
        'scope':'User-approved business goals; developer trial configuration, not production approval. No destination-specific tool, semantic gate or extra model stage.',
        'limitations':['Guest timezone handling remains policy-based; no worldwide local-time guarantee.',
                      'Market styles require individual business trials; no global cultural acceptance claimed.']})
    print('Candidate prepared and schema validated; no paid call or default change')


def initialize():
    if (OUT/'allocation.json').exists(): raise ValueError('Allocation already exists')
    master=environment()
    auth=replay.read(ROOT/'private/quality-budget-20261208.json')
    with master() as db: start=db.get(Record,'model-budget').payload['reserved_cny']
    amount=2.0
    from beta.budget import reserve
    reservation=reserve({'model':'deepseek-flash-business-trial-allocation',
                         'cumulative_task_ceiling_cny':auth['task_stop_at_reserved_cny']},amount)
    replay.write(OUT/'allocation.json',{'master_reservation_id':reservation,'amount_cny':amount,
        'master_start_cny':start,'authorization':'quality-budget-20261208','scope':'Existing remainder only, no additional authorization'})
    profiles=json.loads(os.environ['MODEL_PROFILES'])
    profiles['flash_quality']={**profiles['flash'],'thinking':'enabled','reasoning_effort':'low'}
    for p in profiles.values():p['cumulative_task_ceiling_cny']=amount
    replay.write(OUT/'profiles.json',profiles)
    sessions=replay.configure();engine,_=factory(replay.URL);Base.metadata.create_all(engine)
    cfg=replay.read(OUT/'candidate/configuration.json');cfg['provider']='flash_quality';cfg['policy']['max_output_tokens']=8192
    snapshot=compile_catalog_release(cfg,replay.read(OUT/'candidate/catalog.json'),trial=True)
    with sessions() as db:
        put(db,'budget',{'approved':True,'authorizations':[replay.read(OUT/'allocation.json')],'reserved_cny':0,'limit_cny':amount},id='model-budget')
        release=put(db,'release',snapshot,owner='business-trial');db.commit();rid=release.id
    manifest=replay.read(ROOT/'private/causal-20261209/manifest.json')
    files=[*sorted((ROOT/'beta').glob('*.py')),Path(__file__),Path(replay.__file__),OUT/'candidate/configuration.json',OUT/'candidate/catalog.json']
    manifest.update(release_id=rid,digest=snapshot['digest'],model_spec=snapshot['model_spec'],
        scope='Real customer development replay under business-impact rubric; not a fresh holdout or conversion experiment.',
        files={str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest() for f in files})
    replay.write(OUT/'manifest.json',manifest)
    print(json.dumps({'allocated_existing_cny':amount,'prior_available_cny':auth['task_stop_at_reserved_cny']-start,'release_id':rid}))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['prepare','init','run','settle'])
    p.add_argument('--case',type=int,choices=[1216,1270,1341],default=1270)
    a=p.parse_args()
    if a.action=='prepare':prepare()
    elif a.action=='init':initialize()
    elif a.action=='settle':replay.settle()
    else:
        a.arm='B';a.repeat=1;a.turns=30;asyncio.run(replay.run(a))
