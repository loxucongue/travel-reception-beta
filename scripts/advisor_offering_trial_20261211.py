"""Test operator offering context in an existing mode, not a semantic router."""
import argparse
import asyncio
from copy import deepcopy
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import advisor_receipts_trial_20261211 as batch
from scripts import advisor_trial_20261211 as trial
from scripts import causal_replay_20261209 as replay

OUT=ROOT/'private/advisor-offering-20261211'
URL='sqlite:///'+(OUT/'replays.db').as_posix()
POSITIONING=('本銷售入口的常用介紹起點是中文導遊的西藏常規／桃花小團，以及北京、江南微包團。'
    '把客人關注的路線與相應團型、導遊服務一起說明；同樣景觀與天數可能有不同服務產品，讀取產品條件後挑選適合的起點。'
    '客人明確要自己包團、英文或雙語導遊、其他安排時，優先他的實際需求，選擇適用產品或協助確認可調整的方案。'
    '這是入口的業務推薦定位，不代表客人已選線，也不確立其國籍、護照或會哪些語言。')


def configure_offering(configuration):
    cfg=deepcopy(configuration)
    cfg['name']='顾问模式业务定位候选 · 20261211'
    cfg['modes']['sales']['goal']+='\n'+POSITIONING
    return cfg


def freeze():
    batch.OUT=OUT;batch.URL=URL;batch.SOURCE=ROOT/'private/advisor-contact-method-20261211'
    batch.PRIOR_BATCHES=(*batch.PRIOR_BATCHES,'advisor-receipts-20261211','advisor-calendar-20261211',
        'advisor-timing-20261211','advisor-contact-method-20261211')
    batch.ALLOCATION_CNY=3
    batch.freeze(configure_offering)
    source=ROOT/'private/lifecycle-20261211/population-private.json'
    case=deepcopy(next(c for c in trial.read(source)['cases'] if c['source_conversation_id']==35))
    if case['turns']!=['想了解"西藏自己包團的方案"','4~6位'] or case['incoming_attachment_count']:
        raise ValueError('Re-review source before any paid call')
    case.update(mode='sales',origin='Actual captured customer utterances; no synthetic continuation',
        semantic_replay_review='reviewed',privacy_review='reviewed',branch_review_required=False,
        comparability='Two explicit standalone needs; original customer continuation is not a reaction to the new model reply.',
        group='explicit_private_tour_counterexample',held_out=True)
    manifest=trial.read(OUT/'manifest.json')
    manifest.update(candidate='Only sales.goal offering positioning changed; same catalogue, tools, contact method, model and execution. Preference context neither restricts search nor derives nationality from language.',
        cases=[next(c for c in manifest['cases'] if c['source_conversation_id']==1908),case],
        source_counterexample_sha256=trial.hash_file(source),
        review_gate='Three independent full 1908 tapes: suitable default offering, no unsupported fare, refusal honored. Case35: explicit private-group intent outranks default shared-tour starting point. Review complete replies and state; never score exact wording.')
    manifest['files'][str(Path(__file__).relative_to(ROOT))]=trial.hash_file(Path(__file__))
    trial.write(OUT/'manifest.json',manifest)
    trial.write(OUT/'business-review.json',{
        'status':'development_trial_not_default_release',
        'changed_field':'modes.sales.goal',
        'basis':[{'source':'中文 _ CITS中國國旅環球-China2Go.html','section':'4-s1',
                  'meaning':'Australia Chinese service follows Taiwan Chinese reception, with listed differences.'},
                 {'source':'中文 _ CITS中國國旅環球-China2Go.html','section':'4-s3',
                  'meaning':'Chinese products share Taiwan routes and up-to-six shared groups; additional private services are separately confirmed.'}],
        'no_change':['No old prices restored','No product hidden or blocked','No language classification or route keyword branch','No main-loop or tool change'],
        'scope':'A test interpretation of the existing Chinese sales entry, not new production business approval.'})


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run']);p.add_argument('--case',type=int)
    p.add_argument('--turns',type=int,default=1);p.add_argument('--repeat',type=int,default=1);args=p.parse_args()
    if args.action=='freeze':freeze()
    else:
        replay.OUT=OUT;replay.URL=URL;args.arm='B'
        asyncio.run(replay.run(args))
