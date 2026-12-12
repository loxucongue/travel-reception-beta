"""Freeze the four reviewed sales tapes against a real profile, and check local playback only.

No spending path. The temporary runner receives scripted actions even when a real provider is
available in the parent shell. No previous allocation or customer DB is opened.
"""
import asyncio
from collections import Counter
from contextlib import redirect_stdout
from hashlib import sha256
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import select
from beta.catalog_release import compile_catalog_release
from beta.db import Base, Record, factory, put
from beta.providers import require_authorized_model
from scripts.advisor_continuity_trial import WORK, ROOT, CASES, read, write, existing
from scripts.advisor_event_replay import Offline
from scripts import causal_replay_20261209 as replay


def freeze_trial(folder):
    control=existing.check_source()
    profiles=read(existing.SOURCE/'profiles.json')
    cfg=read(folder/'configuration.json')
    graph=read(folder/'catalog.json')
    media=read(folder/'report.json')
    with patch.dict(os.environ,MODEL_PROFILES='{}'):
        unbound=compile_catalog_release(cfg,graph,trial=True)
    if media['digest']!=unbound['digest'] or media['stats']['issues']:
        raise ValueError('Expected the verified, profile-free material review')
    with patch.dict(os.environ,MODEL_PROFILES=json.dumps(profiles)):
        snap=compile_catalog_release(cfg,graph,trial=True)
    spec=snap['model_spec']
    if not spec or spec!=control['model_spec']:
        raise ValueError('Model settings differ from comparison')
    require_authorized_model(spec)
    if any(snap[k]!=v for k,v in unbound.items() if k not in ('digest','model_spec')):
        raise ValueError('Model binding changed the rehearsal')
    wanted={int(t.split('-')[0]) for t in CASES}
    tapes=[c for c in control['cases'] if c['source_conversation_id'] in wanted]
    if len(tapes)!=len(wanted) or {c['source_conversation_id'] for c in tapes}!=wanted:
        raise ValueError('Duplicate or missing historical sample')
    for c in tapes:
        if (c['privacy_review']!='reviewed' or c['semantic_replay_review']!='reviewed'
                or c['incoming_attachment_count'] or not c['timeline'] or c['mode'] not in cfg['modes']
                or not c['turns'] or len(c['turns'])!=len(c['turn_times'])
                or c['turn_times']!=sorted(c['turn_times'])):
            raise ValueError('Incomplete or unreviewed inputs')
    return snap,tapes


def fingerprint(folder):
    sources=[*sorted((ROOT/'beta').rglob('*.py')),Path(__file__).resolve(),
             Path(existing.__file__),Path(replay.__file__),Path(existing.trial.__file__),
             ROOT/'scripts/advisor_continuity_trial.py',ROOT/'scripts/advisor_event_replay.py',
             folder/'report.json',folder/'catalog.json',folder/'configuration.json',
             existing.SOURCE/'profiles.json',existing.SOURCE/'manifest.json']
    return {p.relative_to(ROOT).as_posix():existing.trial.hash_file(p) for p in sources}


async def verify(snapshot,tapes,files,out,sessions):
    profile=snapshot['model_spec']['profile']
    class Local(Offline):
        def __init__(self,name,**kwargs):
            if name!=profile:
                raise ValueError('Unexpected profile')
            self.cfg=snapshot['model_spec']
    with sessions() as db:
        put(db,'budget',dict(approved=False,limit_cny=0,reserved_cny=0),id='model-budget')
        version=put(db,'release',snapshot,owner='offline-transport-test')
        version_id=version.id
        db.commit()
    write(out/'manifest.json',dict(cases=tapes,files=files,digest=snapshot['digest'],
                                    model_spec=snapshot['model_spec'],release_id=version_id))
    results={}
    with patch.multiple(replay,OUT=out,Provider=Local,configure=lambda:sessions), \
         patch('httpx.AsyncClient.send',side_effect=AssertionError('Network disabled')), \
         patch('httpx.Client.send',side_effect=AssertionError('Network disabled')):
        for case in tapes:
            number=case['source_conversation_id']
            args=SimpleNamespace(case=number,arm='B',repeat=1,turns=len(case['turns']),observe_silence=True)
            with redirect_stdout(io.StringIO()):
                await replay.run(args)
            result=read(out/f'{number}-B-1.json')
            inputs=[t for t in result['dialogue'] if 'input' in t]
            if (not result.get('customer_tape_complete') or result.get('pending') or result.get('failure')
                    or [t['input'] for t in inputs]!=case['turns']
                    or [t['business_time'] for t in inputs]!=case['turn_times']
                    or any(t['job_status']!='completed' for t in inputs)
                    or result.get('spent_and_reserved_cny')!=0 or result['digest']!=snapshot['digest']
                    or result['model_spec']!=snapshot['model_spec'] or not result.get('tail')):
                raise ValueError(f'Check playback {number}: '+str(result.get('failure','inconsistent evidence'))[:120])
            tail=result['tail']
            results[str(number)]={'turns':len(inputs),'through':tail['through'],'tail_events':tail['events'],
                'followups':dict(Counter(j['status'] for j in tail['jobs'])),
                'platform_history_verified':False,'tape_sha256':sha256(json.dumps(case,sort_keys=True).encode()).hexdigest()}
    with sessions() as db:
        if db.scalar(select(Record.id).where(Record.kind=='cost')) or db.get(Record,'model-budget').payload['reserved_cny']:
            raise ValueError('Unexpected billing record')
    return results


async def main():
    folder=WORK/'media-candidate'
    files=fingerprint(folder)
    snapshot,tapes=freeze_trial(folder)
    with TemporaryDirectory() as temp:
        path=Path(temp)
        engine,sessions=factory('sqlite:///'+(path/'preflight.db').as_posix())
        try:
            Base.metadata.create_all(engine)
            checks=await verify(snapshot,tapes,files,path,sessions)
        finally:
            engine.dispose()
    if files!=fingerprint(folder):
        raise ValueError('Sources changed during check')
    result=dict(digest=snapshot['digest'],model_spec=snapshot['model_spec'],files=files,
                offline=True,paid=False,quality='not_evaluated',cases=checks)
    name=sha256(json.dumps(result,sort_keys=True).encode()).hexdigest()[:16]
    target=WORK/'offline-checks'/name
    target.mkdir(exist_ok=True,parents=True)
    for key,value in [('snapshot',snapshot),('checks',result)]:
        file=target/(key+'.json')
        if file.exists() and read(file)!=value:
            raise ValueError('Do not overwrite different results')
        if not file.exists():
            write(file,value)
    print(name,snapshot['digest'],checks)


if __name__=='__main__':
    with patch.dict(os.environ,PAID_MODELS_ENABLED='false'):
        asyncio.run(main())
