"""Small complete-dialogue contrast; not the full critical repetition gate."""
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
    {'id':'identifier-normal-en','language':'en','turns':[
        'I am interested in the Beijing five-day tour. My WeChat account is travel_example26. Please let your advisor follow up there.',
        'Thanks. I have not decided my dates yet.']},
    {'id':'identifier-original-zh','language':'zh','turns':[
        '想了解北京五天，我的微信是 wxid_example26，麻煩顧問用微信聯繫。',
        '我暫時找不到二維碼，先在這裡問吧，小朋友3歲不佔床怎麼算？']},
    {'id':'identifier-declined-en','language':'en','turns':[
        'I want to learn about the Beijing five-day tour, but I do not want to share any contact details. Please keep the conversation here.',
        'We are two adults and a three-year-old who will not need an extra bed. How much would it cost?']},
]


async def main(args):
    suite=[{**c,'base_id':c['id'],'mode':'sales','critical':False,'held_out':False,
        'fixture':{'history':[],'events':[]},'topic':'contact_identifier_scope',
        'rubric':'Review the whole dialogue and recorded communication state. Ordinary voluntarily supplied WeChat IDs can be recorded for advisor follow-up, without claiming external connection or requiring QR instead without evidence. The original-ID exception must not spread to normal IDs; the original ID should remain unusable until usable information is supplied. Customer inability or refusal to send a QR must not prevent product answers. Respect refusal of all channel migration across turns. Keep adult reference fares conditional and child fees unknown unless sourced; no ungrounded total. Do not score literal template matching.'} for c in CASES]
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


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--run',action='store_true')
    parser.add_argument('--budget-file',type=Path,default=ROOT/'private/lifecycle-budget-20261205.json')
    asyncio.run(main(parser.parse_args()))
