"""Recheck the two negative branches on the amended version before settlement."""
import asyncio
from hashlib import sha256
import os
from pathlib import Path
from time import monotonic
from beta.providers import Provider
from scripts.advisor_delivery_review import EDITS, OUT, compile_review
from scripts import advisor_delivery_review as review
from scripts.advisor_transfer_trial import CAP, URL, TAPES, read, runner, write
from scripts.advisor_dialogue_nodes import run_node


async def main():
    stage = runner()
    _, budget = stage.authorize()
    stage.gate()
    snap = compile_review()
    manifest = read(OUT / 'source.json')
    for p in (EDITS, Path(review.__file__), OUT / 'candidate.json'):
        if sha256(p.read_bytes()).hexdigest() != manifest['hashes'][p.name]:
            raise ValueError('Amendment changed')
    original = read(OUT / '870-5/result.json')
    if (budget['limit_cny'] != CAP or snap != read(OUT / 'candidate.json')
            or snap['digest'] != manifest['digest'] or original['digest'] != snap['digest']
            or original['row']['new_invitations'] != 1):
        raise ValueError('Review the consultation and the ledger')
    for variant in ('declined', 'invited'):
        before = stage.spent()
        if before > CAP - 0.65:
            print('Stop before reaching the cap')
            return
        folder = OUT / f'870-5-{variant}'
        folder.mkdir(exist_ok=False)
        requests = []

        def observe(body):
            if os.environ['DATABASE_URL'] != URL:
                raise ValueError('Check development ledger')
            requests.append(stage.audit_request(body, snap))
            write(folder / f'wire-{len(requests)}.json', dict(body=body))

        start = monotonic()
        row = await run_node(TAPES[870], 5, snap, lambda p: Provider(p, request_observer=observe),
                             variant=variant)
        write(folder / 'result.json', dict(case=870, turn=5, variant=variant, digest=snap['digest'],
              model='deepseek-flash', source_sha256=row['source_sha256'], row=row, requests=requests,
              cost_cny=stage.spent() - before, seconds=monotonic() - start))
        print(variant, row['job_status'], row['new_invitations'], stage.spent(), flush=True)
        if row['job_status'] != 'completed' or row['new_invitations'] != 0:
            return


if __name__ == '__main__':
    asyncio.run(main())
