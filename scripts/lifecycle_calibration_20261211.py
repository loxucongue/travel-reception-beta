"""Dec11 calibration: isolated CNY50 slice of the new CNY200 authorization."""
import argparse,asyncio,hashlib,json,os,sys
from copy import deepcopy
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import causal_replay_20261209 as replay
from scripts import business_acceptance_20261210 as acceptance
from scripts.rehearsal_environment import environment
from beta.db import Base,Record,factory,put
from beta.budget import reserve
from beta.catalog_release import compile_catalog_release

OUT=ROOT/'private/lifecycle-20261211'
BATCH=OUT/'calibration'
URL='sqlite:///'+(BATCH/'replays.db').as_posix()
read=replay.read;write=replay.write

def initialize():
    BATCH.mkdir(exist_ok=True)
    if (BATCH/'allocation.json').exists():raise ValueError('Existing allocation; never reserve twice')
    master=environment();auth=read(ROOT/'private/lifecycle-budget-20261211.json')
    with master() as db:before=db.get(Record,'model-budget').payload['reserved_cny']
    assert before==auth['authorization']['spent_at_start']
    rid=reserve({'model':'deepseek-flash-calibration-allocation','cumulative_task_ceiling_cny':auth['task_stop_at_reserved_cny']},50)
    allocation={'master_reservation_id':rid,'amount_cny':50,'master_start_cny':before,'authorization':'lifecycle-budget-20261211.json'}
    write(BATCH/'allocation.json',allocation)
    profiles=json.loads(os.environ['MODEL_PROFILES'])
    profiles['flash_quality']={**profiles['flash'],'thinking':'enabled','reasoning_effort':'low','cumulative_task_ceiling_cny':50}
    profiles['flash']['cumulative_task_ceiling_cny']=50
    write(BATCH/'profiles.json',profiles)
    engine,sessions=factory(URL);Base.metadata.create_all(engine)
    with sessions() as db:
        put(db,'budget',{'approved':True,'limit_cny':50,'reserved_cny':0,'authorizations':[allocation]},id='model-budget');db.commit()
    print('CNY50 calibration slice reserved once; remaining CNY150 not allocated.')

def freeze():
    if (BATCH/'manifest.json').exists():raise ValueError('Frozen candidate already exists')
    source=ROOT/'private/business-quality-20261210/candidate-v14'
    cfg=read(source/'configuration.json');graph=read(source/'catalog.json')
    original=deepcopy(cfg['skills'])
    # Replace method body at its existing responsibility, not new global bans.
    cfg['skills']['planning']['instructions']="""Help the guest make a travel decision with a grounded reference plan. Separate the supplier's local itinerary from the guest's whole holiday. A tour pickup/drop-off identifies where to join and leave the service; it does not determine all flights, extra nights or self-arranged transport. Compare options before deciding a private tour or a route change is necessary.
Use inspected facts for the exact question. Preserve their conditions. Distinguish a documented fact, a conditional suggestion, and an arrangement still needing confirmation. When important links are missing, offer one or two workable directions with those dependencies rather than deciding the whole journey fits or cannot fit. Ask only the next question that changes the recommendation.
Calendar calculations belong to calculate_dates; revise_plan/check_plan records a proposed arrangement, not a booking. When changing a segment, inspect related nights, transport and cost while preserving the rest. City overnight locations do not establish the altitude or difficulty of the day's travel. Avoid declaring a trip safe for an individual; explain sourced practical arrangements and refer health suitability appropriately.
Present the useful conclusion first. The customer need not hear tool names, catalogue internals or every unfilled field. When price is unavailable, offer a concrete advisor enquiry and follow the contact method; extra preference questions cannot create a missing tariff."""
    cfg['skills']['reengagement']['instructions']="""A due event permits considering a helpful return; it does not require a message. Read the last customer response, already shown material, unresolved decisions and contact preferences. Choose one relevant new highlight, a useful comparison or an easy question. Keep it lighter than the main consultation. If they asked for space, declined the trip, or there is no useful new contribution, wait.
Use source facts at their original scope. A local tour endpoint is not an international booking rule; a component time is not a whole-day feasibility calculation. Offer conditional possibilities with the necessary next check, rather than turning a promotional suggestion into a requirement.
An unanswered contact invitation is not a reason to repeat it. A channel refusal still permits ordinary requested help here; respect the configured mode. New inbound messages resume the latest consultation instead of restarting the welcome. Scheduling cannot override ownership, consent or timing policy."""
    cfg['name']='正式会话校准 · 咨询建议与事实范围';cfg['provider']='flash_quality'
    cases=read(OUT/'selected-reviewed.json')['cases']
    assert len(cases)==20 and all(c['privacy_review']=='reviewed' and c['semantic_replay_review']=='reviewed' for c in cases)
    replay.OUT=BATCH;replay.URL=URL;replay.configure()
    snapshot=compile_catalog_release(cfg,graph,trial=True)
    with factory(URL)[1]() as db:release=put(db,'release',snapshot,owner='calibration-20261211');db.commit();rid=release.id
    write(BATCH/'configuration.json',cfg);write(BATCH/'catalog.json',graph)
    write(BATCH/'method-diff.json',{'before':{k:original[k] for k in ['planning','reengagement']},'after':{k:cfg['skills'][k] for k in ['planning','reengagement']},
        'reason':'Dec10 final replay conflated local itinerary, transport connection and whole-holiday requirements. Methods replaced, not new keyword gates.','scope':'Development candidate, not published.'})
    files=[*sorted((ROOT/'beta').glob('*.py')),Path(__file__),ROOT/'scripts/causal_replay_20261209.py',BATCH/'configuration.json',BATCH/'catalog.json',OUT/'selected-reviewed.json']
    write(BATCH/'manifest.json',{'cases':cases,'release_id':rid,'digest':snapshot['digest'],'model_spec':snapshot['model_spec'],
        'files':{str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest() for f in files},
        'gate':'Developer review separate from model scoring; critical failures stop expansion; >=90% acceptable, branch divergence reviewed, no offline conversion claim.'})
    print(json.dumps({'frozen_cases':len(cases),'release':rid}))

async def run(args):
    replay.OUT=BATCH;replay.URL=URL;args.arm='B';args.repeat=1
    await replay.run(args)

async def terminal(args):
    acceptance.OUT=OUT;acceptance.URL=URL;args.tag='calibration';args.repeat=1
    await acceptance.terminal(args)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['init','freeze','run','terminal']);p.add_argument('--case',type=int);p.add_argument('--turns',type=int,default=1);a=p.parse_args()
    if a.action=='init':initialize()
    elif a.action=='freeze':freeze()
    elif a.action=='run':asyncio.run(run(a))
    else:asyncio.run(terminal(a))

