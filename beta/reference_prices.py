"""Reference amounts retain uncertainty; they never become dated fare offers."""
from datetime import timedelta
from decimal import Decimal


def reference_prices(prices, product_id, today, day, window, party_size, children, group_type):
    references, missing = [], set()
    for price in prices:
        if (price.product_id != product_id or price.audience != 'customer' or
                price.kind != 'reference' or price.status != 'approved'):
            continue
        if price.group_type != group_type:
            continue
        if price.party_min is None or price.party_max is None:
            missing.add('party_conditions')
            continue
        if not price.party_min <= party_size <= price.party_max:
            continue
        if children and price.children != 'included':
            missing.add('child_price')
            continue
        terms = price.reference_terms
        if not terms or terms.status != 'approved':
            missing.add('reference_terms_review')
            continue
        if price.conditions or price.eligibility or price.calculation:
            # An executable rule cannot silently disappear when changing kind.
            # Conversion must review its meaning into reference terms first.
            missing.add('reference_condition_conversion')
            continue
        if price.amount is None or price.unit not in ('person', 'group'):
            missing.add('amount_or_unit')
            continue
        if bool(price.valid_from) != bool(price.valid_until):
            missing.add('price_validity')
            continue
        if price.valid_until and price.valid_until < today:
            continue
        first = day or (max(today, window.start) if window else today)
        last = day or (window.end if window else price.valid_until)
        if price.valid_from:
            first = max(first, price.valid_from)
            last = min(last, price.valid_until) if last else price.valid_until
        if last:
            if first > last:
                continue
            # Find a month intersection, not a confirmed departure. Step by
            # months to avoid scanning long unknown-year ranges day by day.
            probe = first
            while probe <= last and terms.months and probe.month not in terms.months:
                if (probe.year, probe.month) == (last.year, last.month):
                    probe = None
                    break
                probe = (probe.replace(day=28) + timedelta(days=4)).replace(day=1)
            if probe is None or probe > last:
                continue
        evidence = lambda items: [{'source_id':e.source_id,'pointer':e.pointer,'sha256':e.sha256} for e in items]
        references.append({
            'offer_id':price.id, 'amount':str(price.amount), 'currency':price.currency, 'unit':price.unit,
            'reference_total':str(price.amount * (Decimal(party_size) if price.unit == 'person' else 1)),
            'total_scope':'illustrative_fare_only', 'party_size':party_size, 'children':children,
            'group_type':group_type, 'requested_departure':day.isoformat() if day else None,
            'valid_from':price.valid_from.isoformat() if price.valid_from else None,
            'valid_until':price.valid_until.isoformat() if price.valid_until else None,
            'validity_state':'documented_range' if price.valid_from else 'year_unconfirmed',
            'months':terms.months, 'description':terms.description,
            'excluded_conditions':terms.exclusions, 'unconfirmed_conditions':terms.unconfirmed,
            'reference_only':True, 'requires_confirmation':True, 'date_applicability':'not_confirmed',
            'evidence':evidence(price.evidence), 'terms_evidence':evidence(terms.evidence),
            'interpretation':'This is a sourced reference, not a fare confirmed for the requested date. '
                'Check the described exclusions against the conversation; do not recommend this amount '
                'as applicable when an exclusion matches. Unknown years and holiday calendars stay unknown. '
                'The illustrative total uses only the displayed unit amount and party; no extras or availability are confirmed.'})
    return references, missing
