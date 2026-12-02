from beta.db import Base,factory,put,Record
from beta.budget import reserve,BudgetExhausted
import pytest

def test_lifecycle_task_budget_cannot_spend_remaining_other_authorizations(tmp_path,monkeypatch):
 url='sqlite:///'+str(tmp_path/'budget.db');monkeypatch.setenv('DATABASE_URL',url)
 engine,sessions=factory(url);Base.metadata.create_all(engine)
 with sessions() as db:
  put(db,'budget',{'approved':True,'limit_cny':150,'reserved_cny':72},id='model-budget');db.commit()
 with pytest.raises(BudgetExhausted):reserve({'model':'test','max_request_cny':1,'cumulative_task_ceiling_cny':72.5})
 with sessions() as db:assert db.get(Record,'model-budget').payload['reserved_cny']==72
