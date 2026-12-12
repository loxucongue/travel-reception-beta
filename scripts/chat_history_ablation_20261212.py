"""Offline sensitivity check only. Never filter operational or primary replay history."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace

from sqlalchemy import select

from beta.db import Job, Record, factory
from scripts.chat_quality_20261212 import OUT, ROOT, URL, trial
from scripts.replay_integrity import historical_prefix


async def run():
    source = OUT / 'basis'
    dest = OUT / 'diagnostic'
    if dest.exists() or (OUT/'settlement.json').exists():
        raise ValueError('Do not repeat or reopen a settled diagnostic')
    trial.OUT, trial.URL = source, URL
    base = trial.verify()
    case = deepcopy(next(c for c in base['cases'] if c['source_conversation_id']==1495))
    args = (case['turn_times'][3],case['turns'][3])
    prior,_ = historical_prefix(case,*args)
    target=prior[-1]
    if (target['source_event']!=47800 or target['role']!='assistant' or
            target['source_attribution']!='ai'):
        raise ValueError('Historical contamination control changed')
    case['timeline']=[e for e in case['timeline'] if e['source_event']!=47800]
    after,_=historical_prefix(case,*args)
    if prior[:-1]!=after:
        raise ValueError('Only the one assistant event may differ')
    with factory(URL)[1]() as db:
        budget=db.get(Record,'model-budget').payload
        if not budget['approved'] or db.scalar(select(Job.id).where(Job.status=='running').limit(1)):
            raise ValueError('Requires the open, idle chat trial')
        # Respect the shared repeat ceiling as well as the child and parent ledgers.
        start=budget['reserved_cny']
        ceiling=min(36.84,budget['limit_cny'],start+2)
        if ceiling-start<1:
            raise ValueError('Not enough headroom for a matched three-run diagnostic')
    (dest/'D').mkdir(parents=True)
    (dest/'profiles.json').write_bytes((source/'profiles.json').read_bytes())
    trial.write(dest/'variant.json',{'cases':[case],'excluded_assistant_event':47800,
        'purpose':'Modified history sensitivity only, never count as real-case acceptance',
        'control':'basis R7/R8/R9','start':start,'ceiling':ceiling})
    files={**base['files']}
    for p in (dest/'profiles.json',dest/'variant.json',ROOT/'scripts/chat_history_ablation_20261212.py'):
        files[str(p.relative_to(ROOT))]=trial.hash_file(p)
    manifest={**base,'cases':[case],'files':files,'nodes':[[1495,4]],'held_out':[]}
    for folder in [dest,dest/'D']:
        trial.write(folder/'manifest.json',manifest)
    trial.OUT=dest
    for repeat in (10,11,12):
        await trial.node(SimpleNamespace(case=1495,turn=4,arm='D',repeat=repeat),batch_ceiling=ceiling)


if __name__=='__main__':
    asyncio.run(run())
