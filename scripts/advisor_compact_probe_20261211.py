"""Small capability diagnostic, NOT a replacement reception loop or acceptance."""
import asyncio
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import causal_replay_20261209 as replay
from scripts import advisor_trial_20261211 as trial
from beta.providers import Provider
from beta.catalog_actions import read_call
from beta.catalog_release import compile_catalog_release
from beta.operating_dates import reference_departures

OUT=ROOT/'private/advisor-calendar-20261211'


async def main():
    replay.OUT=OUT;replay.URL='sqlite:///'+(OUT/'replays.db').as_posix();replay.configure()
    config=trial.read(OUT/'configuration.json');graph=trial.read(OUT/'catalog.json')
    snap=compile_catalog_release(config,graph,trial=True)
    life=trial.read(OUT/'1495-B-1.json');turns=[t for t in life['dialogue'] if 'input' in t]
    assert len(turns)==2 and not life.get('pending') and not life.get('failure')
    product=read_call(snap,'read_catalog',{'ids':['au-cn-p11'],'dimensions':['departure_schedule']},mode='sales')['items'][0]
    schedules=[f for f in product['facts'] if f['key']=='departure_schedule']
    # Finite original supplier calendar, not a hypothetical customer holiday.
    computed=[reference_departures([f],{'start':f['value']['start'],'end':f['value']['end']},11) for f in schedules]
    source={'product':product,'calendar_calculation':computed,
        'customer_needs':{k:v for k,v in turns[1]['trip'].items() if k in ('dates','origin','party_size','duration')},
        'quotation':next((e['result'] for e in turns[1]['tool_evidence'] if e['name']=='quote'),{'status':'not_queried'})}
    messages=[{'role':'user','content':turns[0]['input']},
        {'role':'assistant','content':turns[0]['output']}, {'role':'user','content':turns[1]['input']}]
    system=config['identity']+'\n'+config['skills']['consultation']['instructions']+'\n已取得的本次資料與計算結果：\n'+json.dumps(source,ensure_ascii=False)
    target=OUT/'compact-probe';target.mkdir(exist_ok=True)
    trial.write(target/'inputs.json',{'system':system,'messages':messages,
        'scope':'Diagnostic only: same real customer sentences and first candidate reply, fewer preloaded source facts and no tool loop. Success does not establish full-framework quality or identify the single causal factor. No expected answer supplied.',
        'model_spec':snap['model_spec'],'catalog_digest':snap['digest']})
    for n in range(1,4):
        path=target/f'{n}.json'
        if path.exists():raise ValueError('Preserve diagnostic attempts')
        trial.write(path,{'status':'pending'})
        result={'status':'pending','output':'','usage':[],'model_calls':[]}
        def observe(body):trial.write(target/f'{n}-request.json',{'body':body})
        try:
            async for event in Provider(config['provider'],request_observer=observe).stream(system,messages,[],8192,120,allow_tools=False):
                if event['type']=='text':result['output']+=event['text']
                elif event['type']=='usage':result['usage'].append(event['usage'])
                elif event['type']=='model_metadata':result['model_calls'].append(event['metadata'])
            result['status']='recorded'
        except Exception as exc:
            result.update(status='failed',error=type(exc).__name__+': '+str(exc)[:180])
        trial.write(path,result);print(json.dumps({'probe':n,'status':result['status']}),flush=True)
        if result['status']=='failed':break

if __name__=='__main__':asyncio.run(main())
