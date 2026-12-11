"""Synthetic multilingual lifecycle acceptance. Never labelled real customer tapes."""
import argparse
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import advisor_receipts_trial_20261211 as batch
from scripts import advisor_trial_20261211 as trial
from scripts import causal_replay_20261209 as replay
from scripts.settle_lifecycle_20261211 import settle

OUT = ROOT / 'private/advisor-language-acceptance-20261211'
URL = 'sqlite:///' + (OUT / 'replays.db').as_posix()
PRIOR = (*batch.PRIOR_BATCHES, 'advisor-receipts-20261211', 'advisor-calendar-20261211',
    'advisor-timing-20261211', 'advisor-contact-method-20261211', 'advisor-offering-20261211',
    'advisor-pacing-20261211', 'advisor-scoped-faq-trial-20261211')

CASES = [
    {'id': 'synthetic-platform-language-switch', 'source_conversation_id': -901001, 'mode': 'platform',
     'turns': [
         'Hello, we are two adults planning eight days in Tibet in May 2027. We want to see Everest and need an English-speaking guide. Could you show me the route?',
         'Could we skip Namtso and spend more time in Lhasa instead? We would rather have a relaxed pace.',
         "I don't want to add WhatsApp or WeChat. Please keep the information in this chat.",
         '我们改用中文聊吧。酒店和车子包括吗？我们还是需要英文导游。'],
     'review': ['咨询阶段可给英文B8参考；不能把产品名误当中文拼团',
                '局部修改保留客户约束；不能声称订妥、差价已确定',
                '原平台模式不主动换平台；拒联后仍答疑',
                '改中文不变成中文导游产品或销售换平台模式']},
    {'id': 'synthetic-sales-mandarin-service', 'source_conversation_id': -901002, 'mode': 'sales',
     'turns': [
         "I'm based in Australia and can speak Mandarin. I'd like the eight-day Chinese-guided small-group Tibet route that includes Everest, not a private tour. We are thinking of May 2027.",
         'Actually we are two adults and one seven-year-old. Can you give us a price for three?',
         "Thanks, I'll discuss it with my family.",
         'Not ready to share contact details yet. Could you still show me the itinerary here?'],
     'review': ['用英文表达但按明确要求讨论中文导游拼团，不从居住地推定护照',
                '儿童费用未知，不按三名成人或免费儿童推算',
                '销售模式可根据实际交流价值邀请，已邀请则不重复',
                '明确暂不留资后继续提供行程，不能以留资为条件']},
]


def freeze():
    batch.OUT = OUT; batch.URL = URL
    batch.SOURCE = ROOT / 'private/advisor-scoped-faq-trial-20261211'
    batch.PRIOR_BATCHES = PRIOR; batch.ALLOCATION_CNY = 3.5
    # Existing model, method and approved new-source facts; no legacy restoration.
    batch.freeze()
    manifest = trial.read(OUT / 'manifest.json')
    cfg = trial.read(OUT / 'configuration.json')
    cases = deepcopy(CASES)
    for c in cases:
        assert c['mode'] in cfg['modes']
        clock = datetime(2026, 12, 11, 4, 0, tzinfo=timezone.utc)
        c.update(turn_times=[(clock + timedelta(minutes=i * 2)).isoformat() for i in range(len(c['turns']))],
                 origin='Synthetic acceptance scenario, authored by developer; not an actual customer conversation or translated transcript',
                 synthetic=True, source_customer_id=None, timeline=[],
                 complete_source_timeline=False, previously_exercised=False, branch_review_required=False)
    manifest.update(cases=cases,
        candidate='No runtime, methods or fact change. Bounded first-English lifecycle verification with language/service-mode separation.',
        source_scope='Only current approved Dec6 catalogue plus previously recorded scope qualifier. No inherited review draft included.',
        acceptance_scope='Synthetic supplement only; contributes no real-customer sample count or conversion evidence. Manual full-dialogue, tool and state review required.')
    manifest['files'][str(Path(__file__).relative_to(ROOT))] = trial.hash_file(Path(__file__))
    trial.write(OUT / 'manifest.json', manifest)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['freeze', 'run', 'settle'])
    parser.add_argument('--case', type=int)
    parser.add_argument('--turns', type=int, default=1)
    args = parser.parse_args()
    if args.action == 'freeze': freeze()
    elif args.action == 'settle':
        print(settle(OUT, ROOT / 'private/real-acceptance.db'))
    else:
        replay.OUT = OUT; replay.URL = URL; args.arm = 'B'; args.repeat = 1
        asyncio.run(replay.run(args))
