"""Preserve the interrupted rehearsal and start a separate session on the same child budget."""
import asyncio
from pathlib import Path
from types import SimpleNamespace

from beta.db import Job, factory
from scripts.advisor_transfer_trial import (
    TRIAL, FOLDER, TASK, URL, CAP, DIGEST, AUTH, runner, freeze_rehearsal, read, write, previous)

RETRY = FOLDER/'reconnect'
INTERRUPTED = 1468


def interrupted():
    path=TRIAL/'D'/f'{INTERRUPTED}-B-1.json'
    tape=read(path)
    if (tape.get('failure','').partition(':')[0]!='ConnectTimeout'
            or tape['digest']!=DIGEST or tape['case'] not in read(TRIAL/'manifest.json')['cases']
            or tape['case']['source_conversation_id']!=INTERRUPTED
            or tape['case']['held_out'] or tape['case']['privacy_review']!='reviewed'):
        raise ValueError('Only an interrupted development tape')
    return path,tape


def recovered():
    path,old=interrupted()
    new_path=RETRY/'D'/path.name
    tape=read(new_path)
    if (tape['case']!=old['case'] or tape['session_id']==old['session_id'] or tape['digest']!=DIGEST
            or not tape.get('customer_tape_complete') or not tape.get('tail')
            or tape.get('pending') or tape.get('failure')):
        raise ValueError('Incomplete isolated replay')
    return new_path


def replay():
    stage=runner()
    snap,budget=stage.authorize()
    stage.gate()
    path,tape=interrupted()
    if RETRY.exists() or budget['limit_cny']!=CAP or stage.spent()>CAP-2:
        raise ValueError('One recovery only. Review ledger')
    with factory(URL)[1]() as db:
        parent=db.get(Job,tape['parent_id'])
        if parent.status!='paused' or parent.owner!=tape['session_id']:
            raise ValueError('Old rehearsal must stay paused')
    previous.check_balance(2)
    freeze_rehearsal(FOLDER,'reconnect',[tape['case']],snap,CAP,AUTH,TASK,
                     [Path(__file__).resolve(),TRIAL/'manifest.json',TRIAL/'candidate.json',path])
    write(RETRY/'candidate.json',snap)
    stage.existing.CAPS[2]=CAP
    opts=SimpleNamespace(ids=[str(INTERRUPTED)],stage=3,repeat=[1],version='trial',observe_silence=True)
    asyncio.run(stage.existing.execute(opts,RETRY,URL))
    print(recovered())


if __name__=='__main__':
    replay()
