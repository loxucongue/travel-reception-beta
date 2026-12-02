"""Reserve a conservative per-request maximum before any paid provider call."""
import os

from sqlalchemy import select, text

from beta.db import Record, factory, put, uid


class BudgetExhausted(ValueError):
    """No request was sent; stop the batch without inventing failed answers."""


def reserve(profile, amount=None):
    amount = amount if amount is not None else profile.get("max_request_cny")
    if not isinstance(amount, (float, int)) or amount <= 0:
        raise ValueError("Model profile needs a positive max_request_cny reservation")
    _, sessions = factory()
    with sessions() as db:
        if db.bind.dialect.name == 'sqlite':
            db.execute(text('BEGIN IMMEDIATE'))
        budget = db.scalar(select(Record).where(Record.id == "model-budget", Record.kind == "budget").with_for_update())
        if not budget or not budget.payload.get("approved"):
            raise ValueError("Paid model budget has not been approved")
        spent = float(budget.payload.get("reserved_cny", 0))
        limit = min(float(budget.payload['limit_cny']),float(profile.get('cumulative_task_ceiling_cny',budget.payload['limit_cny'])))
        if spent + amount > limit:
            raise BudgetExhausted("Model budget exhausted; no request sent")
        budget.payload = {**budget.payload, "reserved_cny": spent + amount}
        r = put(db, "cost", {"reserved_cny": amount, "model": profile["model"], "status": "reserved"})
        db.commit()
        return r.id


def settle(id, usage, profile):
    _, sessions = factory()
    with sessions() as db:
        if db.bind.dialect.name == 'sqlite':
            db.execute(text('BEGIN IMMEDIATE'))
        r = db.get(Record, id)
        if r.payload['status'] != 'reserved':
            return
        prices = profile.get('prices_cny_million')
        complete = next((u for u in reversed(usage) if 'prompt_tokens' in u and 'completion_tokens' in u), None)
        if prices and complete:
            hit = min(complete.get('prompt_cache_hit_tokens', 0), complete['prompt_tokens'])
            charge = ((complete['prompt_tokens']-hit)*prices['input'] + hit*prices.get('cached',prices['input']) + complete['completion_tokens']*prices['output'])/1e6
            budget = db.scalar(select(Record).where(Record.id=='model-budget').with_for_update())
            budget.payload={**budget.payload,'reserved_cny':float(budget.payload['reserved_cny'])-r.payload['reserved_cny']+charge}
            r.payload={**r.payload,'status':'settled_upper_bound','charged_cny':charge,'usage':usage,'price_source':profile.get('price_source')}
        else:
            # Missing usage keeps the conservative reservation.
            r.payload = {**r.payload, "status": "completed_reserved", "usage": usage}
        db.commit()
