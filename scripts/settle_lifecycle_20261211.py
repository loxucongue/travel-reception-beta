"""Close only the Dec11 calibration allocation, retaining unknown usage."""
import json
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sqlalchemy import select, text
from beta.db import Job, Record, factory


def settle(batch, master_path, *, reason='Calibration gate not passed; unused cases preserved; unknown usage retained'):
    allocation = json.loads((batch / 'allocation.json').read_text('utf8'))
    child_path = batch / 'replays.db'
    child = factory('sqlite:///' + child_path.as_posix())[1]
    with child() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        if db.scalar(select(Job.id).where(Job.status == 'running').limit(1)):
            raise ValueError('Running jobs must finish or be explicitly reviewed before settlement')
        budget = db.get(Record, 'model-budget')
        spent = float(budget.payload['reserved_cny'])
        if not 0 <= spent <= allocation['amount_cny']:
            raise ValueError('Child amount outside its allocation')
        costs = [r.payload for r in db.scalars(select(Record).where(Record.kind == 'cost'))]
        budget.payload = {**budget.payload, 'approved': False,
            'closed_reason': reason}
        for job in db.scalars(select(Job).where(Job.status == 'evaluation_pending')):
            job.status = 'cancelled'
            job.result = {**job.result, 'reason': 'outside_closed_calibration_window', 'sent': False}
        db.commit()
    master = factory('sqlite:///' + master_path.as_posix())[1]
    with master() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        reservation = db.get(Record, allocation['master_reservation_id'])
        if reservation.payload['status'] == 'settled_allocation':
            if (reservation.payload['charged_cny'] != spent or
                    reservation.payload['child_ledger'] != str(child_path)):
                raise ValueError('Conflicting prior settlement')
        elif reservation.payload['status'] == 'reserved':
            budget = db.get(Record, 'model-budget')
            total = float(budget.payload['reserved_cny']) - allocation['amount_cny'] + spent
            budget.payload = {**budget.payload, 'reserved_cny': total}
            reservation.payload = {**reservation.payload, 'status': 'settled_allocation',
                'charged_cny': spent, 'child_ledger': str(child_path)}
        else:
            raise ValueError('Unknown allocation state')
        db.commit()
    receipt = {'cost_and_reservations_cny': spent,
        'known_cost_cny': sum(c.get('charged_cny', 0) for c in costs),
        'unresolved_request_count': sum(c.get('status') in ('reserved', 'completed_reserved') for c in costs),
        'unused_calibration_cny': allocation['amount_cny'] - spent,
        'authorization': allocation['authorization'], 'child_ledger': str(child_path),
        'status': 'settled_allocation', 'expansion_allocated_cny': 0}
    (batch / 'settlement.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2), 'utf8')
    return receipt


if __name__ == '__main__':
    print(json.dumps(settle(ROOT / 'private/lifecycle-20261211/calibration',
                           ROOT / 'private/real-acceptance.db'), ensure_ascii=False))
