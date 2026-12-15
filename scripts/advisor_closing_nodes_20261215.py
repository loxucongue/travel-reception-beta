"""Bounded first decisions on the original, redacted guest histories. No execution."""
import argparse
import asyncio
from hashlib import sha256
import json
import os

from beta.chat_quality import CHAT_DELIVERY
from beta.providers import Provider
from scripts.advisor_comparison_20261215 import (
    FOCUS, LEAN, MASTER, NODES, RETRY, RHYTHM, check_balance, read, reserve, settle, write,
)


def digest(body):
    return sha256(json.dumps(body,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def prepare(rhythm):
    cases=[]
    selection=([(RETRY,28,12),(RETRY,27,11),(RETRY,21,8),(RETRY,28,12),(RETRY,22,9),(RETRY,5,2)]
               if rhythm else [(RETRY,28,12),(RETRY,27,11),(FOCUS,24,10),(RETRY,28,12),(RETRY,29,13)])
    for folder,number,turn in selection:
        source=folder/f'trial/D/requests/1674-B-1/{number:03d}.json'
        raw=read(source)
        body=raw['body']
        messages=body['messages']
        if (raw['turn']!=turn or raw['case']!='1674-B-1' or raw['body_sha256']!=digest(body)
                or body['model']!='deepseek-flash' or messages[-1]['role']!='user'
                or messages[0]['role']!='system'):
            raise ValueError('Unrecognized source')
        before,mark,_=messages[0]['content'].rpartition('The guest reads plain text in a phone chat.')
        if not mark:
            raise ValueError('Missing style block')
        messages[0]['content']=before+CHAT_DELIVERY
        cases.append((turn,source,body))
    return cases


def without_preload(body):
    # A diagnostic arm only. Preserve all guest messages, permissions,
    # tools, policies and model settings, without injecting stale lookups.
    system=body['messages'][0]
    lines=system['content'].split('\n')
    index=next(i for i,line in enumerate(lines) if line.startswith('Runtime context (data,'))+1
    block=json.loads(lines[index])
    for key in ['current_product_evidence','retrieved_evidence']:
        block['data'].pop(key,None)
    lines[index]=json.dumps(block,ensure_ascii=False)
    system['content']='\n'.join(lines)


async def run(rhythm,lean):
    cases=prepare(rhythm or lean)
    target,cap=(RHYTHM,1) if rhythm else (NODES,1.1)
    if lean:
        target,cap=LEAN,0.85
        for index,(_,_,body) in enumerate(cases,1):
            if digest(body)!=read(RHYTHM/f'{index}.json')['body_sha256']:
                raise ValueError('Different control')
            without_preload(body)
    profile=read(RETRY/'trial/profiles.json')['flash_quality']
    if (profile['model'],profile['base_url'],profile['key_env'])!=(
            'deepseek-flash','https://api.deepseek.com','BETA_TEST_MODEL_KEY'):
        raise ValueError('Profile changed')
    profile['cumulative_task_ceiling_cny']=cap
    check_balance(cap)
    reserve(target,cap)
    os.environ['DATABASE_URL']='sqlite:///'+(target/'replays.db').as_posix()
    os.environ['MODEL_PROFILES']=json.dumps({'flash_quality':profile})
    try:
        for index,(turn,source,body) in enumerate(cases,1):
            def observe(actual):
                if digest(actual)!=digest(body):
                    raise ValueError('Wire mismatch')
            events=[]
            provider=Provider('flash_quality',request_observer=observe)
            async for event in provider.stream(body['messages'][0]['content'],body['messages'][1:],
                                               body['tools'],body['max_tokens'],120):
                if event['type'] in ('tool','text','usage'):
                    events.append(event)
            write(target/f'{index}.json',dict(turn=turn,source=str(source),body_sha256=digest(body),
                  style=CHAT_DELIVERY,events=events,executed=False))
            print('isolated',index,turn,flush=True)
    finally:
        print(settle(target,MASTER,reason='First decisions only. No tools or channels executed.'))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    option=parser.add_mutually_exclusive_group()
    option.add_argument('--rhythm',action='store_true')
    option.add_argument('--lean',action='store_true')
    asyncio.run(run(**vars(parser.parse_args())))
