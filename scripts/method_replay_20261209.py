"""Replace overlapping methods in a separate frozen candidate, not global bans.

Uses the existing causal batch allocation. Does not change any default release.
"""
import argparse
import asyncio
import hashlib
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import causal_replay_20261209 as replay
from beta.catalog_release import compile_catalog_release
from beta.db import put

BASE = replay.OUT
OUT = BASE / 'method-replays'
CANDIDATE = BASE / 'candidate-methods'

METHODS = {
    'consultation': '''Help with the decision the guest is making now. Someone browsing needs useful examples and a reference budget; someone ready to arrange a trip needs the details that change that arrangement. Follow their change of pace.
Read the relevant product facts and answer that question first. Distinguish what the guest actually said from a possible interpretation: household size, for example, does not establish ages or room occupancy. If a detail is not needed for today's answer, leave it open.
Use a few natural chat sentences after any displayed itinerary or quotation, rather than narrating the entire card and its database gaps again. Explain only uncertainty that materially changes this answer, in customer terms. Keep factual qualifications intact. Choose one helpful next step, or let the guest consider; contact invitations follow the contact method.''',
    'contact': '''An optional invitation should make the guest's next step easier: sharing a discussed itinerary with family, refining a proposal, or resolving a quote. First answer what they asked. The sales mode permits an invitation while they are considering; the English-advisor and platform modes retain their configured boundaries.
Look at the actual previous assistant and guest messages before choosing this action. An unanswered invitation is still an invitation: continue helping here. Provided details, refusal, or a request to stay here remain effective across new travel questions and language changes. Record explicit guest communication preferences with update_communication. Never treat an invitation or a local handoff record as a completed external contact.''',
    'planning': '''Read the actual daily activities, arrival/departure days, customer constraints and documented transport before assessing a fit. Use calculate_dates for arithmetic; its calendar span does not tell you how many usable sightseeing days flights leave.
Separate an unchanged reference itinerary from a proposed adaptation. A shorter holiday may invite a different pace, rearranged arrival/departure, or omitted activities; inspect the schedule before deciding which. Offer a tentative direction where evidence supports it, without declaring an unverified change feasible or making the guest extend the holiday. Unknown transport and supplier arrangements remain open.
Use revise_plan/check_plan for saved changes and dependencies. For products with departure_schedule, read matching departures with departure_window_ref from a retrieved calendar record, or departure_window for an explicitly requested period. Product operating windows establish neither weather nor inventory. Ask for flight times or other customer-owned details when they actually determine the next decision, not merely to complete fields.''',
}


def initialize():
    if (OUT / 'manifest.json').exists() or CANDIDATE.exists():
        raise ValueError('Candidate already exists; preserve results')
    sessions = replay.configure()
    OUT.mkdir(); CANDIDATE.mkdir()
    (OUT / 'profiles.json').write_bytes((BASE / 'profiles.json').read_bytes())
    source = BASE / 'candidate-qualified'
    cfg = replay.read(source / 'configuration.json')
    before = {name:cfg['skills'][name]['instructions'] for name in METHODS}
    for name, instructions in METHODS.items():
        cfg['skills'][name]['instructions'] = instructions
    cfg['name'] = '交流阶段与参考规划方法 · 效果待验收'
    replay.write(CANDIDATE / 'configuration.json', cfg)
    (CANDIDATE / 'catalog.json').write_bytes((source / 'catalog.json').read_bytes())
    replay.write(CANDIDATE / 'method-review.json', {'before':before, 'after':METHODS,
        'scope':'Method replacement only; no product facts, policies, tools, model settings or runtime semantic gates changed. Developer review, not production business approval.'})
    cfg['provider'] = 'flash_quality'; cfg['policy']['max_output_tokens'] = 8192
    snapshot = compile_catalog_release(cfg, replay.read(CANDIDATE / 'catalog.json'), trial=True)
    with sessions() as db:
        release = put(db, 'release', snapshot, owner='method-replay'); db.commit(); rid = release.id
    manifest = replay.read(BASE / 'manifest.json')
    files = [*sorted((ROOT / 'beta').glob('*.py')), Path(__file__), Path(replay.__file__),
             CANDIDATE / 'catalog.json', CANDIDATE / 'configuration.json']
    manifest.update(release_id=rid, digest=snapshot['digest'], model_spec=snapshot['model_spec'],
        scope='Real-customer development replay after replacing three overlapping methods. Not held-out acceptance. Same capped causal ledger.',
        files={str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest() for f in files})
    replay.write(OUT / 'manifest.json', manifest)
    print('Frozen methods candidate; same existing budget')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['init','run'])
    parser.add_argument('--case', type=int, choices=[1216,1270,1341], default=1341)
    parser.add_argument('--repeat', type=int, default=1)
    args = parser.parse_args()
    if args.action == 'init': initialize()
    else:
        replay.OUT = OUT
        args.arm = 'B'; args.turns = 30
        asyncio.run(replay.run(args))
