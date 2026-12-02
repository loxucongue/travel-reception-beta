"""Read-only task-cost reconciliation. Missing usage never releases a reservation."""
import json,sqlite3
from collections import defaultdict
from datetime import datetime,timezone
from pathlib import Path


def main():
    authorization_path=Path('private/lifecycle-budget.json')
    authorization=json.loads(authorization_path.read_text())
    boundary=datetime.fromtimestamp(authorization_path.stat().st_mtime,timezone.utc)
    with sqlite3.connect('file:private/real-acceptance.db?mode=ro',uri=True) as db:
        db.execute('BEGIN')
        budget=json.loads(db.execute("select payload from records where id='model-budget'").fetchone()[0])
        records=[json.loads(row[0]) for row in db.execute(
            "select payload from records where kind='cost' and created_at>=?",
            (boundary.replace(tzinfo=None).isoformat(sep=' '),))]
    settled=sum(r.get('charged_cny',0) for r in records)
    reserved=sum(r['reserved_cny'] for r in records if r['status']!='settled_upper_bound')
    delta=budget['reserved_cny']-authorization['authorization']['spent_at_start']
    if abs(settled+reserved-delta)>0.000001:
        raise ValueError('Cost records do not reconcile to the authorized task baseline; do not report attribution')
    models=defaultdict(lambda:{'requests':0,'prompt_tokens':0,'completion_tokens':0,'cache_hit_tokens':0,
                              'settled_estimate_cny':0,'unsettled_or_inflight_reservation_cny':0})
    for r in records:
        m=models[r['model']];m['requests']+=1
        m['settled_estimate_cny']+=r.get('charged_cny',0)
        if r['status']!='settled_upper_bound':m['unsettled_or_inflight_reservation_cny']+=r['reserved_cny']
        usage=next((u for u in reversed(r.get('usage',[])) if 'prompt_tokens' in u and 'completion_tokens' in u),{})
        m['prompt_tokens']+=usage.get('prompt_tokens',0)
        m['completion_tokens']+=usage.get('completion_tokens',0)
        m['cache_hit_tokens']+=usage.get('prompt_cache_hit_tokens',0)
    result={'authorization_id':authorization['authorization']['id'],'task_cap_cny':50,
        'task_spend_and_reservations_cny':round(delta,6),'settled_usage_estimate_cny':round(settled,6),
        'unsettled_or_inflight_reservation_cny':round(reserved,6),
        'task_remaining_cny':round(authorization['task_stop_at_reserved_cny']-budget['reserved_cny'],6),
        'requests':len(records),'by_model':dict(models),'ledger_delta_reconciles':True,
        'record_boundary_utc':boundary.isoformat(),
        'scope':'Usage priced using configured provider prices; not a final provider invoice. Includes reception, summaries, graders and retests. Unknown usage retains reservation. Boundary is task authorization file creation and must reconcile to the cumulative ledger delta.'}
    Path('docs/lifecycle-20261202/cost-reconciliation.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':main()
