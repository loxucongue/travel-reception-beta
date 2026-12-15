"""Independent full rerun after a verified provider connection failure. No history splice."""
import asyncio
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from scripts.advisor_comparison_20261215 import (
    AUTH, CONTINUE, KEY, MASTER, RECHECK, SOCIAL, CASES, build, check_balance, existing,
    freeze_rehearsal, read, reserve, settle, write,
)


def challenge(code,mode,turns):
    return dict(id=f'desk-{code}',source_conversation_id=code,mode=mode,turns=turns,
        turn_times=[f'2026-12-15T10:0{i}:00+08:00' for i in range(len(turns))],
        review_focus='consultation',origin='authored_branch',group='desk',
        privacy_review='synthetic_no_personal_data',held_out=False,timeline=[],
        clock_origin='simulated',complete_source_timeline=False,branch_review_required=True)


def run():
    cap=6
    source=CONTINUE/'trial'
    interrupted=read(source/'D/1674-B-1.json')
    assert_failure=interrupted.get('failure','').startswith('ConnectError')
    if not assert_failure or interrupted['pending']['turn']!=5 or RECHECK.exists():
        raise ValueError('Not a new rerun of the interrupted case')
    snap=build()
    if snap!=read(source/'candidate.json') or snap['model_spec']['model']!='deepseek-flash':
        raise ValueError('Release changed')
    for name,checksum in read(source/'manifest.json')['files'].items():
        if Path(name).parts[0]=='beta' and sha256(Path(name).read_bytes()).hexdigest()!=checksum:
            raise ValueError('Reception implementation drift')
    tape=next(c for c in read(source/'cases.json') if c['source_conversation_id']==1674)
    if tape['privacy_review']!='reviewed' or tape['held_out']:
        raise ValueError('Guest tape not eligible')
    cases=[tape,challenge(981501,'sales',[
        '我們三人想看拉薩五天私人團，不確定費用，請幫忙查價格，只在這裡回覆就好。',
        '前面請你查的團費，現在已經有人在核實了嗎？',
        '謝謝，我先跟朋友討論一下。','我想直接換真人接手，請幫我轉人工。']),
        challenge(981502,'platform',['Can you check a private Tibet tour price for three? Stay in this chat please.',
                                    'Have you actually started checking that price yet?', 'OK, thanks!'])]
    check_balance(cap)
    reserve(RECHECK,cap)
    freeze_rehearsal(RECHECK,'trial',cases,snap,cap,AUTH,KEY,[Path(__file__).resolve(),
        Path(__file__).with_name('advisor_comparison_20261215.py').resolve(),source/'candidate.json',source/'cases.json'])
    write(RECHECK/'trial/candidate.json',snap)
    existing.CAPS[2]=cap
    opts=SimpleNamespace(ids=[str(c['source_conversation_id']) for c in cases],
                         stage=3,repeat=[1],version='trial',observe_silence=True)
    asyncio.run(existing.execute(opts,RECHECK/'trial','sqlite:///'+(RECHECK/'replays.db').as_posix()))
    print(settle(RECHECK,MASTER,reason='One fresh full tape and two refusal/progress branches only.'))


def language_review():
    cap=7.5
    source=RECHECK/'trial'
    if SOCIAL.exists() or not (RECHECK/'settlement.json').exists():
        raise ValueError('Check prior settlement')
    snap=build()
    old=read(source/'candidate.json')
    if (not snap['trial_only'] or snap['execution_contract']!='advisor-continuity-v11'
            or old['execution_contract']!='advisor-continuity-v10'
            or any(snap[key]!=old[key] for key in ('model_spec','rules','catalog'))):
        raise ValueError('Check language trial configuration')
    cases=read(source/'cases.json')+[c for c in read(CONTINUE/'trial/cases.json') if c['source_conversation_id']!=1674]
    ids=[str(c['source_conversation_id']) for c in cases]
    if (len(ids)!=6 or set(ids)!=set(map(str,(*CASES,981501,981502)))
            or any(c['privacy_review'] not in ('reviewed','synthetic_no_personal_data') or c['held_out'] for c in cases)):
        raise ValueError('Unreviewed input')
    check_balance(cap)
    reserve(SOCIAL,cap)
    freeze_rehearsal(SOCIAL,'trial',cases,snap,cap,AUTH,KEY,[Path(__file__).resolve(),
        Path(__file__).with_name('advisor_comparison_20261215.py').resolve(),source/'candidate.json',
        source/'cases.json',CONTINUE/'trial/cases.json'])
    write(SOCIAL/'trial/candidate.json',snap)
    existing.CAPS[2]=cap
    opts=SimpleNamespace(ids=ids,stage=3,repeat=[1],version='trial',observe_silence=True)
    asyncio.run(existing.execute(opts,SOCIAL/'trial','sqlite:///'+(SOCIAL/'replays.db').as_posix()))
    print(settle(SOCIAL,MASTER,reason='Same six tapes, revised social reactions only.'))


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--language',action='store_true')
    if parser.parse_args().language:
        language_review()
    else:
        run()
