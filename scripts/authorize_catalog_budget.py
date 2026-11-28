"""Record the explicit 2026-11-28 additional 30 CNY once, without resetting costs."""
import json
from pathlib import Path
import sqlite3

ROOT = Path(__file__).resolve().parents[1]
MARKER = 'catalog-v2-20261128-additional-30'


def main():
    path = ROOT/'private/budget-allocation.json'
    allocation = json.loads(path.read_text(encoding='utf8'))
    db = sqlite3.connect(ROOT/'private/real-acceptance.db')
    try:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT payload FROM records WHERE id=?', ('model-budget',)).fetchone()
        if not row: raise ValueError('Existing cumulative budget not found')
        budget = json.loads(row[0])
        grants = budget.get('authorizations', [])
        if not any(g.get('id') == MARKER for g in grants):
            if budget['limit_cny'] != 41: raise ValueError('Budget changed; reconcile before granting')
            grants.append({'id': MARKER, 'additional_cny': 30, 'spent_at_start': budget.get('reserved_cny', 0),
                           'scope': 'source extraction, catalogue-v2 real-model evaluation and retests'})
            budget.update(limit_cny=71, authorizations=grants)
            db.execute('UPDATE records SET payload=? WHERE id=?', (json.dumps(budget), 'model-budget'))
        db.commit()
        allocation.update(approved_total_cny=80, local_cap_cny=71, server_cap_cny=9,
                          current_grant=MARKER, additional_cny=30)
        temp = path.with_suffix('.tmp')
        temp.write_text(json.dumps(allocation, ensure_ascii=False, indent=2), encoding='utf8')
        temp.replace(path)
        print(json.dumps({'cumulative_local_limit': budget['limit_cny'], 'spent_preserved': budget['reserved_cny'],
                          'new_grant': 30, 'cumulative_all_hosts_limit': 80}))
    finally:
        db.close()


if __name__ == '__main__': main()
