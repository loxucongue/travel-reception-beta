"""One separate replay of a connection failure, within the original five and shared cap.

Never resume a partially executed turn. Keep the failed tape, any uncertain
charge, and every prior receipt intact. Use a different isolated session.
"""
import argparse
import asyncio
from pathlib import Path
from types import SimpleNamespace

from beta.db import Job, factory
from scripts.advisor_sequence_20261216 import (
    AUTH, CAP, FIRST, FOLDER, NEXT, TASK, URL, build, ensure_allocation,
    existing, freeze_rehearsal, read, revise, write,
)

RECOVERY = FOLDER/'reconnect'


def verify_failed(cid):
    if cid not in FIRST:
        raise ValueError('Out of scope')
    tape = read(NEXT/'D'/f'{cid}-B-2.json')
    original = read(NEXT/'manifest.json')
    if (tape['digest'] != original['digest'] or tape['case']['source_conversation_id'] != cid
            or tape['case'] not in original['cases'] or tape['case']['held_out']
            or tape['case']['privacy_review'] != 'reviewed'
            or tape.get('failure','').partition(':')[0] != 'ConnectTimeout'):
        raise ValueError('Only a documented connection failure is eligible')
    with factory(URL)[1]() as db:
        parent = db.get(Job, tape['parent_id'])
        if parent.status != 'paused' or parent.owner != tape['session_id']:
            raise ValueError('Check failed evaluation')
    return tape


def run(cid):
    ensure_allocation()
    failed = verify_failed(cid)
    snap = revise(build())
    if snap != read(NEXT/'candidate.json') or failed['digest'] != snap['digest']:
        raise ValueError('Use the same release')
    if not RECOVERY.exists():
        freeze_rehearsal(FOLDER, 'reconnect', read(NEXT/'manifest.json')['cases'], snap,
                         CAP, AUTH, TASK, [Path(__file__).resolve(), NEXT/'manifest.json', NEXT/'candidate.json'])
        write(RECOVERY/'candidate.json', snap)
    if (read(RECOVERY/'candidate.json') != snap or (RECOVERY/'D'/f'{cid}-B-3.json').exists()):
        raise ValueError('Check candidate and preserve prior attempts')
    existing.CAPS[2] = CAP
    opts = SimpleNamespace(ids=[str(cid)], stage=3, repeat=[3], version='trial', observe_silence=True)
    asyncio.run(existing.execute(opts, RECOVERY, URL))


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('case', type=int, choices=FIRST)
    run(parser.parse_args().case)
