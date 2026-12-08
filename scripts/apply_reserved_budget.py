"""Apply a locally reserved allocation once; never reset historical cost records."""
import json
import sys
from sqlalchemy import select
from beta.db import Record, factory, put


def apply(sessions, allocation):
    assert allocation['purpose']=='console-acceptance-20261208'
    assert 0<float(allocation['amount_cny'])<=3
    assert allocation['local_reservation_id'] and allocation['local_task_ceiling_cny']>0
    with sessions() as db:
        budget=db.scalar(select(Record).where(Record.id=='model-budget').with_for_update())
        assert budget and budget.payload.get('approved')
        if old:=db.get(Record,allocation['id']):return old.payload
        before=float(budget.payload['reserved_cny'])
        # Discard unused older allowance rather than borrowing across batches.
        limit=before+float(allocation['amount_cny'])
        result={**allocation,'remote_start_cny':before,'remote_ceiling_cny':limit,
                'previous_limit_cny':budget.payload['limit_cny']}
        budget.payload={**budget.payload,'limit_cny':limit,
                        'allocation_receipts':[*budget.payload.get('allocation_receipts',[]),allocation['id']]}
        put(db,'budget_allocation',result,id=allocation['id']);db.commit();return result


if __name__=='__main__':
    _,sessions=factory()
    print(json.dumps(apply(sessions,json.load(open(sys.argv[1],encoding='utf8')))))
