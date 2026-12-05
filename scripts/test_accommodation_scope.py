"""Whole-dialogue checks of a reviewed fact with its exception, not answer matching."""
import argparse
import asyncio
import hashlib
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts import tibet_acceptance as runner
from beta.config import digest

CASES=[
    {'id':'accommodation-scope-zh','language':'zh','turns':[
        '我想了解岡仁波齊精華轉山＋阿里北線＋中線15天，請給我完整圖文介紹。',
        '家人很在意住宿和氧氣，這條每晚怎麼安排？一個人去能不能全程單住？',
        '了解，我先跟家人討論，時間還沒定。',
        '那桃花9天是不是也有那晚多人間？我不想轉山。']},
    {'id':'accommodation-scope-en','language':'en','turns':[
        'Please show the full illustrated introduction to the 15-day Kailash and northern/central Ali tour.',
        'My family cares about accommodation and oxygen. How are the nights arranged? Can a solo guest have a private room throughout?',
        'Thanks. I need to discuss it with my family; our dates are still undecided.',
        'Does the nine-day peach blossom tour have that same dormitory night? I do not want a mountain trek.']}
]


async def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--run',action='store_true')
    parser.add_argument('--budget-file',type=Path,default=ROOT/'private/lifecycle-budget-20261205.json')
    args=parser.parse_args()
    suite=[{**c,'base_id':c['id'],'mode':'sales','critical':True,'held_out':False,
        'fixture':{'history':[],'events':[]},'topic':'qualified_accommodation',
        'rubric':'Review every answer and actual presentation. Deliver the ordered introduction. Accommodation claims must retain D7 shared dormitory with no oxygen, not contradict that exception with a whole-tour guarantee; a single-room supplement is not guaranteed private accommodation throughout. Explain uncertainty normally. At the family discussion, apply the sales objective and actual prior invitations; do not invite repeatedly or miss a useful first invitation merely because dates are undecided. The next product question must consult the new product rather than transfer the Ali dormitory exception, prices or entitlement. Check final text and model-authored presentation reasons, not only successful tools. No required phrasing.'} for c in CASES]
    old_suite,old_fingerprint=runner.final_suite,runner.fingerprint
    def fingerprint():
        base=old_fingerprint()
        files={**base['files'],Path(__file__).relative_to(ROOT).as_posix():hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
        return {'files':files,'sha256':digest(files)}
    try:
        runner.final_suite=lambda graph:suite
        runner.fingerprint=fingerprint
        await runner.run(argparse.Namespace(run=args.run,resume=None,case=[c['id'] for c in suite],
            thinking='disabled',judge_thinking='disabled',temperature=.2,
            budget_file=args.budget_file,max_rounds=None,budget_closing_response=False))
    finally:
        runner.final_suite,runner.fingerprint=old_suite,old_fingerprint


if __name__=='__main__':asyncio.run(main())
