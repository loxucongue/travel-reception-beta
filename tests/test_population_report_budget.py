import copy
import pytest
from scripts.report_lifecycle_population import current_grant_cost


def example():
    grant={'id':'new-grant','spent_at_start':170,'task_cap_cny':30}
    return {'reserved_cny':182,'authorizations':[{'id':'old-grant'},grant]}, {
        'authorization':grant,'task_stop_at_reserved_cny':200}


def test_incremental_grant_uses_its_actual_cap_and_start():
    ledger,authorization=example();before=copy.deepcopy(ledger)
    result=current_grant_cost(ledger,authorization)
    assert result['task_spend_and_reservations_cny']==12
    assert result['task_remaining_cny']==18
    assert result['cost_authorization_cap_cny']==30
    assert ledger==before


def test_old_grant_cannot_inherit_later_spending():
    ledger,authorization=example();authorization['authorization']={'id':'old-grant'}
    with pytest.raises(ValueError,match='current authorization'):
        current_grant_cost(ledger,authorization)


@pytest.mark.parametrize('ceiling,spent',[(201,182),(200,169),(200,201)])
def test_inconsistent_authorization_fails_instead_of_showing_false_balance(ceiling,spent):
    ledger,authorization=example();ledger['reserved_cny']=spent;authorization['task_stop_at_reserved_cny']=ceiling
    with pytest.raises(ValueError,match='reconcile'):
        current_grant_cost(ledger,authorization)
