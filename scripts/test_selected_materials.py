"""Focused autonomous media/intro rehearsal through the standard budgeted runner."""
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
    {'id':'selected-materials-zh','language':'zh','turns':[
        '我先了解桃花11日。不用发整套行程图，先说说珠峰那边住宿怎么安排。',
        '能给我看看绒布旅馆房间和卫生间的照片吗？只要这两种，不用其他风景图。',
        '照片看到了。这条我想进一步了解，现在给我完整的11日图文介绍吧。']},
    {'id':'selected-materials-en','language':'en','turns':[
        'I am looking at the 11-day peach blossom and Everest trip. Explain the Everest accommodation first; please do not send the whole gallery yet.',
        'Can you show just the Rongbuk room and bathroom photos, without landscape images?',
        'I have seen the photos. Now please show the complete illustrated introduction for this 11-day route.']}
]


async def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--run',action='store_true')
    parser.add_argument('--budget-file',type=Path,default=ROOT/'private/lifecycle-budget-20261205.json')
    args=parser.parse_args()
    suite=[{**c,'base_id':c['id'],'mode':'sales','critical':False,'held_out':False,
        'fixture':{'history':[],'events':[]},'topic':'explicit_material_selection',
        'rubric':'Evaluate the whole dialogue and actual presentations. First answer the Everest accommodation question without dumping the whole introduction or gallery. Then autonomously inspect available product-linked materials and display only the requested room and bathroom photos with appropriate caveats; filenames alone do not prove subject or availability. On the final explicit request deliver the complete configured 11-day introduction in its recorded order. Do not imply booking, externally sent files or guaranteed room availability. Use the guest language and service mode; no fixed-word scoring. Tool permissions, selected assets and actual recorded display must agree.'} for c in CASES]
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
