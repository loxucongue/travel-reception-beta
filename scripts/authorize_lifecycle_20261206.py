"""Register this conversation's confirmed additional CNY 50 exactly once."""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MARKER = 'real-lifecycle-20261206-additional-50'


def main():
    path = ROOT / 'private/lifecycle-budget-20261206.json'
    with sqlite3.connect(ROOT / 'private/real-acceptance.db') as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute("SELECT payload FROM records WHERE id='model-budget' AND kind='budget'").fetchone()
        if not row:
            raise ValueError('Existing cumulative ledger required')
        budget = json.loads(row[0])
        grants = budget['authorizations']
        existing = [g for g in grants if g['id'] == MARKER]
        if len(existing) > 1:
            raise ValueError('Duplicate authorization')
        if existing:
            grant = existing[0]
        else:
            if grants[-1]['id'] != 'real-lifecycle-20261205-additional-50':
                raise ValueError('Authorization baseline changed')
            grant = {'id': MARKER, 'additional_cny': 50,
                     'spent_at_start': budget['reserved_cny'], 'task_cap_cny': 50,
                     'scope': 'Confirmed additional maximum CNY 50 for Flash lifecycle fixes and multi-turn retests; previous charges and unknown reservations retained',
                     'authorized_at': datetime.now(timezone.utc).isoformat()}
            grants.append(grant)
            budget['limit_cny'] += 50
            db.execute("UPDATE records SET payload=? WHERE id='model-budget'", (json.dumps(budget),))
        receipt = {'authorization': grant,
                   'task_stop_at_reserved_cny': grant['spent_at_start'] + grant['task_cap_cny']}
        if path.exists() and json.loads(path.read_text(encoding='utf8')) != receipt:
            raise ValueError('Existing receipt disagrees with ledger')
        db.commit()
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding='utf8')
    tmp.replace(path)
    print(json.dumps(receipt, ensure_ascii=False))


if __name__ == '__main__':
    main()
