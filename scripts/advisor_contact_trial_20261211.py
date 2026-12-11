"""Test executable contact-method guidance, without forcing invitations."""
import argparse
import asyncio
from copy import deepcopy
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import advisor_receipts_trial_20261211 as batch
from scripts import advisor_trial_20261211 as trial
from scripts import causal_replay_20261209 as replay

OUT=ROOT/'private/advisor-contact-method-20261211'
URL='sqlite:///'+(OUT/'replays.db').as_posix()
EXECUTION_METHOD=('實際執行：當你決定這輪適合邀請聯絡方式時，把已答覆的內容和自然邀請合成一則完整回覆，'
    '以 present(kind="contact_invitation", customer_message=完整回覆) 提交，系統會同時保存回覆及邀請記錄，這輪即完成。'
    '這只是邀請的執行方式，不改變是否應邀請的判斷；不邀請時照常回答。下一輪依實際回覆與記錄承接，尚未回應不等於已取得聯絡方式。')


def configure_method(configuration):
    cfg=deepcopy(configuration)
    cfg['name']='顾问邀联方法与执行衔接候选 · 20261211'
    cfg['skills']['contact']['instructions']+='\n'+EXECUTION_METHOD
    return cfg


def freeze():
    batch.OUT=OUT;batch.URL=URL;batch.SOURCE=ROOT/'private/advisor-timing-20261211/breadth'
    batch.PRIOR_BATCHES=(*batch.PRIOR_BATCHES,'advisor-receipts-20261211','advisor-calendar-20261211','advisor-timing-20261211')
    batch.ALLOCATION_CNY=4
    batch.freeze(configure_method)
    manifest=trial.read(OUT/'manifest.json')
    manifest.update(candidate='Same facts and advisor methods; one operational paragraph connects a model-chosen invitation to the existing atomic presentation action. Grouped-topic arguments also validate before execution. Neither change determines intent or forces an invitation.',
        cases=[c for c in manifest['cases'] if c['source_conversation_id'] in (1658,1908)],
        review_gate='Read complete replies and source facts; verify invitations actually have receipts, no unnecessary repeat, refusal preserved. Three independent 1658 replays if the first is usable; 1908 refusal counterexample. No phrase-matching quality score, no global acceptance claim.')
    manifest['files'][str(Path(__file__).relative_to(ROOT))]=trial.hash_file(Path(__file__))
    trial.write(OUT/'manifest.json',manifest)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run']);p.add_argument('--case',type=int)
    p.add_argument('--turns',type=int,default=1);p.add_argument('--repeat',type=int,default=1);args=p.parse_args()
    if args.action=='freeze':freeze()
    else:
        replay.OUT=OUT;replay.URL=URL;args.arm='B'
        asyncio.run(replay.run(args))
