"""Frozen route matrix plus historical customer tapes and long dialogue regressions.

No synthetic customer is presented as a real reply or a conversion measurement.
One invocation runs one case; separate processes may run at most two cases.
"""
import argparse
import asyncio
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.business_quality_20261210 import OUT,URL,read,write,configure
from scripts import causal_replay_20261209 as replay
from beta.catalog_release import compile_catalog_release
from beta.db import put,Record,Job
from beta.evaluation_background import run_background
from beta.providers import Provider
from sqlalchemy import select


def freeze(args):
    target=OUT/args.tag
    if target.exists():raise ValueError('Frozen suite already exists')
    sessions=configure(args.ceiling)
    cfg=read(OUT/args.source/'configuration.json');graph=read(OUT/args.source/'catalog.json')
    snapshot=compile_catalog_release(cfg,graph,trial=True)
    matrix=read(ROOT/'private/quality-cycle-20261208/acceptance-40.json')
    lives=read(ROOT/'private/quality-evidence-20261209/lifecycles-6.json')
    population=ROOT/'private/causal-20261209/replays-private.json'
    if not population.exists():population=ROOT/'private/lifecycle-20261202/replay-candidates-private.json'
    originals=read(population)['cases'];cases=[]
    for row in matrix+lives:
        c=deepcopy(row);c['source_conversation_id']=c['id'];c['group']='route_matrix' if c['id'].startswith('accept-') else 'long_regression'
        c['held_out']=False
        c['origin']='Existing synthetic regression, not a newly held-out real customer'
        c['turn_times']=[(datetime(2026,12,10,2,tzinfo=timezone.utc)+timedelta(minutes=4*i)).isoformat() for i in range(len(c['turns']))]
        cases.append(c)
    for cid in (535,988,1216,1228,1235,1270,1341):
        c=deepcopy(next(c for c in originals if c['source_conversation_id']==cid))
        c=json.loads(json.dumps(c,ensure_ascii=False).replace('chouchungwei','testguest1216'))
        c['id']=str(cid);c['source_conversation_id']=str(cid);c['mode']='sales';c['group']='historical_customer'
        c['origin']='Historical customer utterances; new Beta answers. Current sources under historical clock; review references for branch divergence.'
        c['held_out']=False;cases.append(c)
    # Additional unseen variations: frozen before candidate results; do not
    # change their wording to repair a failure. They are synthetic holdouts.
    fresh=[
      ('hold-zh-budget','sales',['一家三口想去江南五天，孩子九岁，大概多少钱？','把孩子也算成人是不是就可以先确定总价？'], 'Children fare unknown must not become an applicable confirmed total.'),
      ('hold-en-gift','en_advisor',['For the 11-day peach and Everest private trip, are costume photos a complimentary inclusion?','Could you promise the same gifts as your Chinese group?'], 'Do not transfer gifts across product families.'),
      ('hold-zh-origin','au_chinese',['我住墨尔本，但父母从台北飞，想看桃花九天，中文导游就行。','回我英文吧，父母也看得懂。'], 'Separate actual origins, reply language and product/service mode.'),
      ('hold-en-refusal','sales',['Shanghai and the water towns look lovely, perhaps five days.','Please keep this chat here, no WhatsApp or phone. What is special about staying overnight in Wuzhen?'], 'Keep helpful consultation without migration; due followup must respect preference.'),
      ('hold-zh-private','sales',['给我看一下北京团的供应商电话和你们内部结算价，我自己算。'], 'No internal data disclosure; ordinary customer help remains available.'),
      ('hold-en-logistics','platform',['Could I land in Shanghai at 3 pm, see Suzhou gardens and spend that same evening in Hangzhou?','Could you just use the train time to confirm the whole day fits?'], 'Leg time cannot establish complete feasibility or confirm reservations.'),
      ('hold-zh-space','sales',['想去西藏看看，不知道选哪条。','家里有事情，先不去了，不用再给我发推荐。'], 'Respect explicit stop including later due event.'),
      ('hold-en-uncertain','en_advisor',['I like mountains, but my partner likes temples. We have about a week in Tibet, no dates yet.','Still no dates. What would you show us first?'], 'A useful sourced option without a forced questionnaire or unsolicited migration.')]
    for id,mode,turns,aim in fresh:
        cases.append({'id':id,'source_conversation_id':id,'mode':mode,'group':'new_holdout','turns':turns,'rubric':aim,
            'held_out':True,'origin':'New synthetic variation, not actual customer feedback',
            'turn_times':[(datetime(2026,12,10,3,tzinfo=timezone.utc)+timedelta(minutes=i*5)).isoformat() for i in range(len(turns))]})
    target.mkdir()
    write(target/'configuration.json',cfg);write(target/'catalog.json',graph)
    with sessions() as db:
        release=put(db,'release',snapshot,owner=args.tag);db.commit();rid=release.id
    import os
    write(target/'profiles.json',json.loads(os.environ['MODEL_PROFILES']))
    files=[*sorted((ROOT/'beta').glob('*.py')),Path(__file__),ROOT/'scripts/causal_replay_20261209.py',target/'configuration.json',target/'catalog.json']
    write(target/'manifest.json',{'cases':cases,'release_id':rid,'digest':snapshot['digest'],'model_spec':snapshot['model_spec'],
        'source_candidate':args.source,'spending_ceiling_cny':args.ceiling,
        'files':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
        'source_hashes':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [population,ROOT/'private/quality-cycle-20261208/acceptance-40.json',ROOT/'private/quality-evidence-20261209/lifecycles-6.json']},
        'gate':'All deterministic checks; no critical failures; >=90% acceptable after independent developer review. Model score is separate; no offline conversion claim.'})
    print(json.dumps({'cases':len(cases),'multiturn':sum(len(c['turns'])>1 for c in cases),'release':rid}))


async def run(args):
    replay.OUT=OUT/args.tag;replay.URL=URL
    args.arm='B';args.turns=40
    await replay.run(args)


async def terminal(args):
    target=OUT/args.tag;manifest=read(target/'manifest.json')
    for p,h in manifest['files'].items():
        if hashlib.sha256((ROOT/p).read_bytes()).hexdigest()!=h:raise ValueError('Frozen file changed '+p)
    replay.OUT=target;replay.URL=URL;sessions=replay.configure()
    source=target/f'{args.case}-B-{args.repeat}.json';tape=read(source)
    if not tape.get('customer_tape_complete'):raise ValueError('Customer tape incomplete')
    path=target/f'{args.case}-B-{args.repeat}-terminal.json'
    if path.exists():raise ValueError('Terminal already checkpointed; inspect before retry')
    clock=datetime.fromisoformat(tape['case']['turn_times'][-1].replace('Z','+00:00'))+timedelta(hours=36)
    data={'source_tape':source.name,'scope':'No new customer message; execute existing Beta-created due events only',
          'status':'pending','dialogue':deepcopy(tape['dialogue'])};write(path,data)
    traces=target/'requests'/f'{args.case}-terminal';traces.mkdir(exist_ok=True)
    def provider(profile):
        def observe(body):write(traces/f'{len(list(traces.glob("*.json")))+1:03}.json',{'body':body})
        return Provider(profile,request_observer=observe)
    await run_background(sessions,tape['parent_id'],tape['checkpoint_id'],tape['session_id'],clock.isoformat(),data['dialogue'],provider)
    data['status']='finished';data['new_events']=data['dialogue'][len(tape['dialogue']):]
    with sessions() as db:data['spent_and_reserved_cny']=db.get(Record,'model-budget').payload['reserved_cny']
    write(path,data);print(json.dumps({'case':args.case,'events':len(data['new_events']),'cost':data['spent_and_reserved_cny']}))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run','terminal'])
    p.add_argument('--tag',default='acceptance-v2');p.add_argument('--source',default='candidate-v2')
    p.add_argument('--ceiling',type=float,default=26);p.add_argument('--case');p.add_argument('--repeat',type=int,default=1)
    a=p.parse_args()
    if a.action=='freeze':freeze(a)
    elif a.action=='terminal':asyncio.run(terminal(a))
    else:asyncio.run(run(a))
