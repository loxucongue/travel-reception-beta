"""Reserve a conservative per-request maximum before any paid provider call."""
import os

from sqlalchemy import select

from beta.db import Record, factory, put, uid


def reserve(profile):
    amount = profile.get("max_request_cny")
    if not isinstance(amount, (float, int)) or amount <= 0:
        raise ValueError("Model profile needs a positive max_request_cny reservation")
    _, sessions = factory()
    with sessions() as db:
        budget = db.scalar(select(Record).where(Record.id == "model-budget", Record.kind == "budget").with_for_update())
        if not budget or not budget.payload.get("approved"):
            raise ValueError("Paid model budget has not been approved")
        spent = float(budget.payload.get("reserved_cny", 0))
        if spent + amount > float(budget.payload["limit_cny"]):
            raise ValueError("Model budget exhausted; no request sent")
        budget.payload = {**budget.payload, "reserved_cny": spent + amount}
        r = put(db, "cost", {"reserved_cny": amount, "model": profile["model"], "status": "reserved"})
        db.commit()
        return r.id


def settle(id, usage, profile):
    _, sessions = factory()
    with sessions() as db:
        r = db.get(Record, id)
        # Keep the full reservation if prices or complete usage are unavailable.
        r.payload = {**r.payload, "status": "completed_reserved", "usage": usage}
        db.commit()
