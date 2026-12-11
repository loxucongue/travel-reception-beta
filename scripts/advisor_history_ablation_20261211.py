"""Diagnostic only: remove prior reply prose, keep current tool trace and facts.

This is not a runtime history policy or lifecycle acceptance. It tests whether
old assistant claims contribute to a reproduced error. No tool is executed.
"""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sys
import time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from beta.providers import Provider
from scripts import advisor_timing_check_trial_20261211 as batch
from scripts import causal_replay_20261209 as replay
from scripts import advisor_trial_20261211 as trial


async def run():
    manifest=trial.read(batch.OUT/'manifest.json')
    for name,digest in manifest['files'].items():
        if trial.hash_file(ROOT/name)!=digest:raise ValueError('Frozen source changed: '+name)
    target=batch.OUT/'history-diagnostic';target.mkdir(exist_ok=True)
    source=batch.OUT/'requests/1495-B-1/014.json'
    body=trial.read(source)['body'];assert body['model']=='deepseek-flash'
    messages=body['messages'][1:];ablation=deepcopy(messages)
    last_user=max(i for i,m in enumerate(messages) if m['role']=='user')
    ablation=[m for i,m in enumerate(ablation) if not(i<last_user and m['role']=='assistant')]
    frozen={'source':str(source.relative_to(ROOT)),'sha256':trial.hash_file(source),
        'system':body['messages'][0]['content'],'messages':{'A':messages,'B':ablation},
        'tools':body.get('tools',[]),'max_tokens':body['max_tokens'],
        'scope':'Same final real-node provider input. B removes older assistant prose only. Customer events, current tool trace, configuration and evidence unchanged. Tools are recorded but not executed. Not a deployment proposal.'}
    path=target/'inputs.json'
    if path.exists():
        if trial.read(path)!=frozen:raise ValueError('Diagnostic inputs changed')
    else:trial.write(path,frozen)
    replay.OUT=batch.OUT;replay.URL=batch.URL;replay.configure()
    profile=trial.read(batch.OUT/'configuration.json')['provider']
    for repeat in (1,2):
        for arm in ('A','B') if repeat==1 else ('B','A'):
            path=target/f'{arm}-{repeat}.json'
            if path.exists():
                if trial.read(path)['status']!='recorded':raise ValueError('Inspect prior incomplete call')
                continue
            result={'arm':arm,'repeat':repeat,'status':'pending','output':'','tools':[],'usage':[]}
            trial.write(path,result);started=time.monotonic()
            def observe(request):trial.write(target/f'{arm}-{repeat}-request.json',{'body':request})
            try:
                async for event in Provider(profile,request_observer=observe).stream(
                    frozen['system'],frozen['messages'][arm],frozen['tools'],frozen['max_tokens'],120):
                    if event['type']=='text':result['output']+=event['text']
                    elif event['type']=='tool':result['tools'].append({k:v for k,v in event.items() if k!='reasoning_content'})
                    elif event['type']=='usage':result['usage'].append(event['usage'])
                result['status']='recorded'
            except Exception as exc:result.update(status='failed',error=type(exc).__name__+': '+str(exc)[:180])
            result['elapsed_seconds']=round(time.monotonic()-started,3);trial.write(path,result)
            print(json.dumps({k:result[k] for k in ('arm','repeat','status','elapsed_seconds')}),flush=True)
            if result['status']!='recorded':return


if __name__=='__main__':asyncio.run(run())
