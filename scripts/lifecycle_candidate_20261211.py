"""Versioned method experiments share one isolated calibration ledger."""
import argparse,asyncio,hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts.lifecycle_calibration_20261211 import BATCH,URL,read,write,replay,acceptance
from beta.catalog_release import compile_catalog_release
from beta.db import put,factory

def freeze(tag):
    target=BATCH/tag
    if target.exists():raise ValueError('Preserve existing candidate')
    cfg=read(BATCH/'configuration.json');graph=read(BATCH/'catalog.json');manifest=read(BATCH/'manifest.json')
    cfg['skills']['consultation']['instructions']='''Help the traveller with the decision they are making now. Understand what each fact describes before using it: an interval can describe possible departure dates, a stay, or a deadline. The customer's wording and corrections are the evidence; an earlier assistant inference is not. Keep the known part, leave the rest open, and ask one useful question if the distinction changes the recommendation. When the customer corrects a premise, revise the affected needs and recommendations, not just the visible wording.
Answer with inspected product facts and relevant material, in the customer's own style. Ordinary messages can be short; requested schedules may be detailed. Convert missing facts into a useful next step instead of narrating a catalogue audit. A suggested place is not a customer preference, and a hotel name alone does not establish its pickup or transport arrangements.
Continue answerable questions after an unanswered invitation. If they decline the trip, close naturally. When a quote needs an advisor, offer a concrete enquiry under the contact method rather than asking more preferences that cannot supply the tariff.
Use calculate_dates after establishing what the dates mean. Preserve the difference between supplier service dates and the customer's whole holiday. Nights, inclusive dates, and full days available are different quantities; arrival/departure hours need actual transport evidence. Use documented modules for reference plans and inspect related nights, travel and cost when changing a segment.'''
    cfg['skills']['planning']['instructions']='''Build a grounded reference plan around the customer's actual constraints. First establish what each date or duration refers to: possible departure window, local stay, return deadline, or total leave. Preserve uncertainty and correct an earlier interpretation when new customer evidence changes it. Arithmetic can test a proposed interpretation; it cannot establish what the customer meant.
Keep supplier itinerary and whole holiday separate. Pickup/drop-off describes the local service, not international flights or required extra nights. Compare options before deciding a private tour or changed route is necessary. When transport links are missing, offer conditional directions and the next necessary check, rather than declaring the whole journey fits or cannot fit.
Inspect relevant source facts at their original scope. Distinguish documented facts, conditional suggestions and arrangements still needing confirmation. Use calculate_dates for arithmetic and revise_plan/check_plan for a proposed arrangement, not a booking. Review connected nights, transport and cost when modifying a segment. City overnight altitude does not establish the altitude or difficulty of the travel day or medical suitability for an individual.
Give the useful conclusion first; avoid listing every unknown. If no applicable price is available, offer an advisor enquiry under the contact method.'''
    cfg['name']='正式会话校准 · 需求关系与更正 v2'
    target.mkdir();write(target/'configuration.json',cfg);write(target/'catalog.json',graph)
    write(target/'profiles.json',read(BATCH/'profiles.json'))
    replay.OUT=BATCH;replay.URL=URL;replay.configure()
    snap=compile_catalog_release(cfg,graph,trial=True)
    with factory(URL)[1]() as db:r=put(db,'release',snap,owner=tag);db.commit();rid=r.id
    files=[*sorted((ROOT/'beta').glob('*.py')),Path(__file__),ROOT/'scripts/causal_replay_20261209.py',target/'configuration.json',target/'catalog.json',ROOT/'private/lifecycle-20261211/selected-reviewed.json']
    write(target/'manifest.json',{**manifest,'release_id':rid,'digest':snap['digest'],'model_spec':snap['model_spec'],
        'files':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
        'parent_candidate':str(BATCH.relative_to(ROOT)),'change':'Replace consultation and planning methods; no semantic rule in code. Failure case 1495 is development, remaining cases remain unseen until run.'})
    print(json.dumps({'candidate':tag,'release':rid}))

async def run(a):
    replay.OUT=BATCH/a.tag;replay.URL=URL;a.arm='B';a.repeat=1
    await replay.run(a)

async def terminal(a):
    acceptance.OUT=BATCH;acceptance.URL=URL;a.repeat=1
    await acceptance.terminal(a)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run','terminal']);p.add_argument('--tag',default='candidate-v2');p.add_argument('--case',type=int);p.add_argument('--turns',type=int,default=1);a=p.parse_args()
    if a.action=='freeze':freeze(a.tag)
    else:asyncio.run(run(a) if a.action=='run' else terminal(a))
