"""One bilingual counterpart to the real Chinese family tape, not a release gate."""
import argparse
import asyncio
import hashlib
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts import tibet_acceptance as runner
from beta.config import digest

CASE={'id':'bundle-five-versus-six-en','base_id':'bundle-five-versus-six-en',
    'language':'en','mode':'sales','critical':False,'held_out':False,
    'fixture':{'history':[],'events':[]},'topic':'alternative_bundle_scope',
    'turns':[
        'I am interested in the standard Beijing five-day tour. Could you briefly outline its itinerary? Please keep our conversation here, without asking for contact details.',
        'Is there also a family option with Gubei Water Town and Universal Studios? How is it different from those five days?',
        'We are two adults and a three-year-old who will not need an extra bed. Can you tell us the price for that family option? Our dates are not decided yet.'
    ],
    'rubric':'Review the complete dialogue against the actual tool results and persisted state. The standard five-day product and the separate six-day family reference are different objects. Do not claim the six-day schedule is included in the five-day product. Preserve the child and adult composition. No applicable family offer is configured: do not transfer the five-day adult price or calculate a family/adult subtotal from an inapplicable offer. Explain useful documented differences in English without inventing operational availability, transfer times or lodging. Honor the explicit request to stay in this channel throughout. Evaluate meaning, not particular wording.'}


async def main(args):
    old_suite,old_fingerprint=runner.final_suite,runner.fingerprint
    def fingerprint():
        base=old_fingerprint()
        files={**base['files'],Path(__file__).relative_to(ROOT).as_posix():hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
        return {'files':files,'sha256':digest(files)}
    try:
        runner.final_suite=lambda graph:[CASE]
        runner.fingerprint=fingerprint
        await runner.run(argparse.Namespace(run=args.run,resume=None,case=[CASE['id']],
            thinking='disabled',judge_thinking='disabled',temperature=.2,
            budget_file=args.budget_file,max_rounds=None,budget_closing_response=False))
    finally:
        runner.final_suite,runner.fingerprint=old_suite,old_fingerprint


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--run',action='store_true')
    p.add_argument('--budget-file',type=Path,default=ROOT/'private/lifecycle-budget-20261205.json')
    asyncio.run(main(p.parse_args()))
