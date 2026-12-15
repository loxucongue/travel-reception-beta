"""Offline evidence checks. No database, model, credentials or transcript required."""
from copy import deepcopy

from scripts.replay_chat import itinerary_summary, resolved_rows
from scripts.sales_stage_review_20261216 import policy_cancel


def test_hide_only_superseded_empty_timer_snapshots():
    deferred = dict(job_id="a", job_status="evaluation_pending", output="", metrics={}, tool_evidence=[])
    final = dict(job_id="a", job_status="completed", terminal_action="wait")
    customer = dict(deferred, input="hello")
    pending = dict(deferred, job_id="b")
    partial = dict(deferred, tool_evidence=[dict(name="quote")])
    tape = [customer, deferred, deferred, pending, partial, final]
    before = deepcopy(tape)
    assert resolved_rows(tape) == [customer, pending, partial, final]
    assert resolved_rows([final, deferred]) == [final, deferred]
    assert tape == before


def test_policy_noop_never_hides_business_failure():
    row = dict(job_status="cancelled", metrics={"sent": False, "reason": "current_policy"})
    assert policy_cancel(row)
    assert not policy_cancel(dict(row, input="question"))
    assert not policy_cancel(dict(row, output="partial result"))
    assert not policy_cancel(dict(row, job_status="failed"))
    assert not policy_cancel(dict(row, metrics={"reason": "unknown"}))


def test_itinerary_receipt_shows_public_activities_only():
    trip = dict(days=[dict(day=2, activities=[dict(value="Walk", evidence=["internal"]),
                                              dict(value="Call +1 202 555 0146")]),
                      dict(day=5, activities=[])])
    view = itinerary_summary(dict(details=dict(itinerary=trip), evidence=["internal"]))
    assert "第2天" in view and "Walk" in view
    assert all(s not in view for s in ("第5天", "internal", "0146"))
    assert not itinerary_summary(dict(details={}))
