"""Isolate history-role anchoring, with unchanged facts/methods/model.

Experimental provider wrapper only. No production fallback, no text editing,
no semantic classifier and no extra model. Historical roles remain explicit.
"""
import argparse
import asyncio
from contextlib import aclosing
from copy import deepcopy
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import advisor_trial_20261211 as trial
from scripts.rehearsal_environment import environment
from beta.db import Base, Record, put, factory
from beta.catalog_release import compile_catalog_release
from beta.providers import Provider

OUT=ROOT/'private/advisor-history-20261211'
SOURCE=ROOT/'private/advisor-quality-20261211/source-v3'
URL='sqlite:///'+(OUT/'replays.db').as_posix()


def recorded_history(messages):
    """Only completed earlier dialogue becomes a transcript, never tool protocol.

    The last user entry before the current tool loop remains the current input.
    Earlier roles/content are kept verbatim as records rather than continued as
    this model's own claims. No new customer event is created in persistence.
    """
    copied=deepcopy(messages)
    boundary=next((i for i,m in enumerate(copied) if m.get('tool_calls') or m['role']=='tool'),len(copied))
    current=next((i for i in range(boundary-1,-1,-1) if copied[i]['role']=='user'),None)
    if current is None or current==0:return copied
    records=copied[:current]
    # Refuse to rewrite a non-dialogue prefix or a previously framed history.
    if any(m['role'] not in ('user','assistant') for m in records):return copied
    transcript={'origin':'recorded_conversation','customer_message':False,
        'scope':'Earlier customer and team communication, with original roles and wording. Team claims record what was said, not proof of customer needs or product facts. The following separate customer message is the current request.',
        'records':records}
    return [{'role':'user','content':json.dumps(transcript,ensure_ascii=False)},*copied[current:]]


class HistoryProvider(Provider):
    async def stream(self,system,messages,*args,**kwargs):
        async with aclosing(super().stream(system,recorded_history(messages),*args,**kwargs)) as events:
            async for event in events:yield event


def freeze():
    if OUT.exists():raise ValueError('Existing trial must not be overwritten')
    master=environment();auth=trial.read(ROOT/'private/lifecycle-budget-20261211.json')
    prior=[trial.read(ROOT/'private/lifecycle-20261211/calibration/settlement.json'),
           trial.read(ROOT/'private/advisor-quality-20261211/settlement.json')]
    if any(r['unresolved_request_count'] for r in prior):raise ValueError('Unresolved prior usage')
    expected=auth['authorization']['spent_at_start']+sum(r['known_cost_cny'] for r in prior)
    with master() as db:spent=db.get(Record,'model-budget').payload['reserved_cny']
    if abs(spent-expected)>1e-6:raise ValueError('Master ledger changed; reconcile first')
    amount=12
    OUT.mkdir()
    from beta.budget import reserve
    rid=reserve({'model':'deepseek-flash-history-allocation',
        'cumulative_task_ceiling_cny':auth['authorization']['spent_at_start']+50},amount)
    allocation={'master_reservation_id':rid,'amount_cny':amount,'master_start_cny':spent,
        'authorization':'lifecycle-budget-20261211.json','scope':'Existing first-calibration remainder, history framing and untested nodes'}
    trial.write(OUT/'allocation.json',allocation)
    profiles=trial.read(SOURCE/'profiles.json')
    for p in profiles.values():p['cumulative_task_ceiling_cny']=amount
    trial.write(OUT/'profiles.json',profiles)
    trial.OUT=OUT;trial.URL=URL;sessions=trial.configure(amount)
    Base.metadata.create_all(factory(URL)[0])
    with sessions() as db:
        put(db,'budget',{'approved':True,'limit_cny':amount,'reserved_cny':0,'authorizations':[allocation]},id='model-budget');db.commit()
    graph=trial.read(SOURCE/'catalog.json');cfg=trial.read(SOURCE/'D/configuration.json')
    trial.write(OUT/'catalog.json',graph)
    for arm in 'CD':
        (OUT/arm).mkdir();trial.write(OUT/arm/'configuration.json',cfg)
        snap=compile_catalog_release(cfg,graph,trial=True)
        with sessions() as db:r=put(db,'release',snap,owner='history-'+arm);db.commit();rid=r.id
        trial.write(OUT/arm/'manifest.json',{'release_id':rid,'digest':snap['digest'],'model_spec':snap['model_spec'],
            'arm':arm,'history_format':'transcript' if arm=='D' else 'chat_roles'})
    manifest=trial.read(SOURCE/'manifest.json')
    files=[*sorted((ROOT/'beta').glob('*.py')),Path(__file__),ROOT/'scripts/advisor_trial_20261211.py',
        OUT/'catalog.json',OUT/'profiles.json',*(OUT/a/'configuration.json' for a in 'CD')]
    manifest.update(files={str(p.relative_to(ROOT)):trial.hash_file(p) for p in files},
        experiment='Only prior-dialogue role framing changes; original text, same current source catalogue, same methods and Flash settings. Both arms prepare current product evidence and customer focus.')
    trial.write(OUT/'manifest.json',manifest)
    print('Existing CNY12 reserved within first CNY50 calibration; no extra authorization.')


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','node']);p.add_argument('--case',type=int);p.add_argument('--turn',type=int)
    p.add_argument('--arm',choices=['C','D'],default='D');p.add_argument('--repeat',type=int,default=1)
    args=p.parse_args()
    if args.action=='freeze':freeze()
    else:
        trial.OUT=OUT;trial.URL=URL
        if args.arm=='D':trial.Provider=HistoryProvider
        asyncio.run(trial.node(args))
