"""Test explicit missing timing information before changing runtime behavior."""
import argparse
import asyncio
from copy import deepcopy
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import advisor_receipts_trial_20261211 as batch
from scripts import advisor_trial_20261211 as trial
from scripts import causal_replay_20261209 as replay
from beta.providers import Provider

OUT=ROOT/'private/advisor-timing-20261211'
URL='sqlite:///'+(OUT/'replays.db').as_posix()


def freeze():
    batch.OUT=OUT;batch.URL=URL;batch.SOURCE=ROOT/'private/advisor-calendar-20261211'
    batch.PRIOR_BATCHES=(*batch.PRIOR_BATCHES,'advisor-receipts-20261211','advisor-calendar-20261211')
    batch.ALLOCATION_CNY=4
    batch.freeze()
    manifest=trial.read(OUT/'manifest.json')
    manifest['candidate']='Diagnostic of explicitly unrecorded return/holiday constraints; runtime remains unchanged until evidence supports it.'
    manifest['files'][str(Path(__file__).relative_to(ROOT))]=trial.hash_file(Path(__file__))
    trial.write(OUT/'manifest.json',manifest)


async def probe():
    replay.OUT=OUT;replay.URL=URL;replay.configure()
    original=trial.read(ROOT/'private/advisor-calendar-20261211/compact-probe/inputs.json')
    inputs=deepcopy(original)
    inputs['system']+='\n当前客户条件的缺项（记录状态，不是新增业务规则）：\n'+trial.json.dumps({
        'return_deadline':{'state':'not_recorded'},
        'whole_trip_holiday_period':{'state':'not_recorded'},
        'available_days':{'state':'not_recorded'},
        'scope':'这些字段没有客户来源记录，不能用产品建议日期填充。客户已记录的是出发范围；请结合原话承接当前问题。'},ensure_ascii=False)
    target=OUT/'gap-probe';target.mkdir(exist_ok=True)
    trial.write(target/'inputs.json',inputs)
    profile=trial.read(OUT/'configuration.json')['provider']
    for n in range(1,4):
        path=target/f'{n}.json'
        if path.exists():raise ValueError('Preserve previous attempt')
        result={'status':'pending','output':'','usage':[],'model_calls':[]}
        trial.write(path,result)
        def observe(body):trial.write(target/f'{n}-request.json',{'body':body})
        try:
            async for event in Provider(profile,request_observer=observe).stream(inputs['system'],inputs['messages'],[],8192,120,allow_tools=False):
                if event['type']=='text':result['output']+=event['text']
                elif event['type']=='usage':result['usage'].append(event['usage'])
                elif event['type']=='model_metadata':result['model_calls'].append(event['metadata'])
            result['status']='recorded'
        except Exception as exc:
            result.update(status='failed',error=type(exc).__name__+': '+str(exc)[:180])
        trial.write(path,result);print(trial.json.dumps({'probe':n,'status':result['status']}),flush=True)
        if result['status']=='failed':break


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','probe']);args=p.parse_args()
    if args.action=='freeze':freeze()
    else:asyncio.run(probe())
