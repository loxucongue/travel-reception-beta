"""Register the user's Dec10 incremental CNY50 grant once; preserve every old charge."""
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]
MARKER='business-quality-20261210-additional-50'

def main():
    path=ROOT/'private/business-budget-20261210.json'
    with sqlite3.connect(ROOT/'private/real-acceptance.db') as db:
        db.execute('BEGIN IMMEDIATE')
        budget=json.loads(db.execute("select payload from records where id='model-budget' and kind='budget'").fetchone()[0])
        existing=[g for g in budget['authorizations'] if g['id']==MARKER]
        if len(existing)>1:raise ValueError('Duplicate grant')
        if existing:grant=existing[0]
        else:
            grant={'id':MARKER,'additional_cny':50,'task_cap_cny':50,
                   'spent_at_start':budget['reserved_cny'],'previous_limit_cny':budget['limit_cny'],
                   'authorized_at':datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
                   'scope':'User approved start after proposed additional CNY50 in staged 8/18/14/10 validation. Flash only; no real channel send.'}
            budget['authorizations'].append(grant);budget['limit_cny']+=50
            db.execute("update records set payload=? where id='model-budget'",(json.dumps(budget),))
        receipt={'authorization':grant,'task_stop_at_reserved_cny':grant['spent_at_start']+50,
                 'previous_balances_not_reused':True}
        if path.exists() and json.loads(path.read_text('utf8'))!=receipt:raise ValueError('Receipt mismatch')
        db.commit()
    tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(receipt,ensure_ascii=False,indent=2),'utf8');tmp.replace(path)
    print(json.dumps(receipt,ensure_ascii=False))

if __name__=='__main__':main()
