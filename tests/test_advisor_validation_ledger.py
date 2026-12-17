from types import SimpleNamespace

import pytest

from scripts import advisor_validation_ledger as funds
from scripts.advisor_validation import select, validate_requests


def test_reconcile_bounds_known_and_unfinished():
    info = {'amount_cny': 8}
    b = dict(approved=True, authorizations=[info], reserved_cny=1.34, limit_cny=8)
    base = dict(model='deepseek-flash', reserved_cny=0.6)
    billed = [dict(base, status='settled_upper_bound', charged_cny=0.14),
              dict(base, status='completed_reserved'), dict(base, status='reserved')]
    assert funds.check_child(b, billed, info, True) == pytest.approx(1.34)
    for change in (dict(approved=False), dict(reserved_cny=0.14), dict(limit_cny=18),
                   dict(authorizations=[])):
        with pytest.raises(ValueError):
            funds.check_child({**b, **change}, billed, info, True)
    with pytest.raises(ValueError):
        funds.check_child(dict(b, reserved_cny=1.9), [dict(billed[0], charged_cny=0.7), *billed[1:]], info, True)


def test_cross_phase_holds_rejected_before_spending(monkeypatch, tmp_path):
    monkeypatch.setattr(funds, 'WORK', tmp_path)
    monkeypatch.setattr(funds, 'AUTH', tmp_path/'grant.json')
    auth = dict(id=funds.TASK, additional_cny=50, task_cap_cny=50,
                phases=funds.ORIGINAL_CAPS, previous_limit_cny=102, spent_at_start=50)
    funds.write(funds.AUTH, auth)
    b = dict(authorizations=[auth], reserved_cny=58, limit_cny=152, approved=True)
    info = dict(phase='baseline', amount_cny=8, authorization='grant.json', master_start_cny=50,
                master_reservation_id='example')
    (tmp_path/'baseline').mkdir()
    funds.write(tmp_path/'baseline/allocation.json', info)
    hold = dict(model=funds.TASK, status='reserved', phase='baseline', reserved_cny=8)
    db = SimpleNamespace(get=lambda *_: SimpleNamespace(payload=hold))
    assert funds.verify_grant(db, b, 'baseline', active=True) == auth
    for bad in [dict(phase='sales'), dict(reserved_cny=9), dict(model='other'), dict(status='settled_allocation')]:
        h = SimpleNamespace(get=lambda *_: SimpleNamespace(payload={**hold, **bad}))
        with pytest.raises(ValueError):
            funds.verify_grant(h, b, 'baseline', active=True)


def test_disallow_races(tmp_path, monkeypatch):
    monkeypatch.setattr(funds, 'WORK', tmp_path/'sample')
    with funds.exclusive('first'):
        with pytest.raises(FileExistsError):
            with funds.exclusive('second'):
                pytest.fail('Concurrent use')
    with funds.exclusive('next'):
        pass


def test_no_unreviewed_or_duplicate_development_input(tmp_path):
    row = dict(source_conversation_id=1, group='calibration', held_out=False,
               privacy_review='reviewed', turns=['a'], turn_times=['2026-11-01'])
    assert select([row], [1]) == [row]
    for bad in [dict(held_out=True), dict(privacy_review='pending'), dict(turn_times=[])]:
        with pytest.raises(ValueError):
            select([{**row, **bad}], [1])
    with pytest.raises(ValueError):
        select([row, row], [1])
    (tmp_path/'D').mkdir()
    validate_requests(tmp_path, {1:row}, [1], 1)
    funds.write(tmp_path/'D/1-B-1.json', {'customer_tape_complete': True})
    for n in (1,2):
        with pytest.raises(ValueError):
            validate_requests(tmp_path, {1:row}, [1], n)


def test_only_flash_with_audited_tariff():
    profile = dict(model='deepseek-flash', base_url='https://api.deepseek.com', thinking='enabled',
                   key_env='BETA_TEST_MODEL_KEY', reasoning_effort='low',
                   prices_cny_million={'input':2,'output':8,'cached':0.04})
    funds.check_profile(profile)
    for bad in (dict(model='another'),dict(base_url='https://example.org/'),
                dict(prices_cny_million={'input':2,'output':8,'cached':3})):
        with pytest.raises(ValueError):
            funds.check_profile({**profile, **bad})


def test_sibling_completion_never_retargets_provider_ledger(tmp_path, monkeypatch):
    import os
    from beta.db import Base, put, factory
    from beta.budget import settle, reserve
    monkeypatch.setattr(funds, 'WORK', tmp_path/'runs')
    monkeypatch.setattr(funds, 'MASTER', tmp_path/'master.db')
    monkeypatch.setattr(funds, 'AUTH', tmp_path/'grant.json')
    monkeypatch.setattr(funds.old, 'sessions', lambda: pytest.fail('Environment-mutating factory'))
    stage = funds.WORK/'baseline'
    stage.mkdir(parents=True)
    auth = dict(id=funds.TASK, additional_cny=50, task_cap_cny=50, phases=funds.ORIGINAL_CAPS,
                previous_limit_cny=102, spent_at_start=50)
    funds.write(funds.AUTH, auth)
    info = dict(phase='baseline', amount_cny=8, authorization='grant.json', master_start_cny=50,
                master_reservation_id='example')
    funds.write(stage/'allocation.json', info)
    main, ledger = factory('sqlite:///'+funds.MASTER.as_posix())
    child, dbs = factory(funds.url('baseline'))
    for engine in main, child:
        Base.metadata.create_all(engine)
    with ledger.begin() as db:
        put(db, 'budget', dict(approved=True, authorizations=[auth], reserved_cny=58, limit_cny=152),
            id='model-budget')
        put(db, 'cost', dict(model=funds.TASK, status='reserved', phase='baseline', reserved_cny=8), id='example')
    with dbs.begin() as db:
        put(db, 'budget', dict(approved=True, authorizations=[info], reserved_cny=0, limit_cny=8), id='model-budget')
    monkeypatch.setenv('DATABASE_URL', funds.url('baseline'))
    profile = dict(model='deepseek-flash', prices_cny_million=dict(input=2, output=8))
    rid = reserve(profile, 0.5)
    assert funds.audit('baseline') == 0.5
    assert os.environ['DATABASE_URL'] == funds.url('baseline')
    settle(rid, [{'prompt_tokens': 20, 'completion_tokens': 100}], profile)
    assert funds.audit('baseline') == pytest.approx(0.00084)
    with ledger() as db:
        assert funds.budget(db).payload['reserved_cny'] == 58
    main.dispose()
    child.dispose()


def test_transfer_only_uses_later_phase_caps():
    before=funds.ORIGINAL_CAPS
    after=funds.CAPS
    assert sum(before.values())==sum(after.values())==50
    assert [after[p] for p in ['baseline','facts']]==[before[p] for p in ['baseline','facts']]==[8,12]
    assert after['repair']==10 and after['sales']+after['full']==20
    assert funds.transfer_terms()['additional_cny']==0 and funds.PROTECTED==45


def test_repair_refuses_missing_amendment_even_if_total_fits(tmp_path,monkeypatch):
    monkeypatch.setattr(funds,'AUTH',tmp_path/'auth.json')
    auth=dict(id=funds.TASK,phases=funds.ORIGINAL_CAPS,previous_limit_cny=110,spent_at_start=10,
              task_cap_cny=50,additional_cny=50)
    funds.write(funds.AUTH,auth)
    b=dict(authorizations=[auth],reserved_cny=10,approved=True,limit_cny=160)
    db=SimpleNamespace(get=lambda *args:None)
    with pytest.raises(ValueError,match='approved reallocation'):
        funds.verify_grant(db,b,'repair',active=False)


def test_combined_cap_counts_closed_phases_without_reclaiming_unknown_usage(monkeypatch,tmp_path):
    monkeypatch.setattr(funds,'WORK',tmp_path)
    for phase,amount in [('baseline',5.35433944),('facts',10.29971416),('repair',9.46708608)]:
        (tmp_path/phase).mkdir()
        funds.write(tmp_path/phase/'settlement.json',{'cost_and_reservations_cny':amount})
    terms=funds.pooled_terms()
    assert terms['combined_cny']==24.87 and terms['additional_cny']==0 and terms['protected_cny']==45
    funds.write(tmp_path/'repair/settlement.json',{'cost_and_reservations_cny':9.99})
    with pytest.raises(ValueError,match='crosses grant'):
        funds.pooled_terms()
