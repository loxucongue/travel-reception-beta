"""Inspect recorded fare bands without inventing a customer's missing inputs."""
from copy import deepcopy


def conditional_quotes(service, product_id, departure, party_size, children,
                       group_type, departure_window, acknowledgements, party_bounds=None):
    from beta.domain import CountRange
    bounds=CountRange.model_validate(party_bounds).model_dump() if party_bounds else {}
    if party_size is not None and (type(party_size) is not int or party_size < 1):
        raise ValueError('Invalid party size')
    if children is not None and (type(children) is not int or children < 0 or
                                 (party_size is not None and children > party_size)):
        raise ValueError('Invalid child count')
    if group_type is not None and group_type not in ('shared', 'private', 'custom'):
        raise ValueError('Unknown group type')
    missing_inputs = [key for key, value in [('party_size', party_size), ('children', children),
                                           ('group_type', group_type)] if value is None]
    prices = {p.id: p for p in service.catalog.prices if p.product_id == product_id and
              p.audience == 'customer' and p.status == 'approved' and p.kind in ('retail', 'reference')}
    probes = set()
    for price in prices.values():
        if price.party_min is None or price.party_max is None: continue
        # Incomplete rows cannot nominate an executable type. They must
        # neither mask a valid sibling rate nor fail a contextual lookup.
        if price.group_type == 'unknown': continue
        if group_type is not None and price.group_type != group_type: continue
        lower=max(price.party_min, children or 0, bounds.get('min') or 1)
        upper=min(price.party_max, bounds.get('max') or price.party_max)
        count = party_size if party_size is not None else lower
        if not lower <= count <= upper: continue
        probes.add((count, children if children is not None else 0, price.group_type))
    offers = {}; references = {}; gaps = set(); gap_details = {}; prerequisites = {}; base = {}; inapplicable = []
    terms = {}
    for count, child_count, group in sorted(probes):
        result = service.quote(product_id, departure, count, child_count, group, departure_window,
                               verified_acknowledgements=acknowledgements)
        # A later, unpriced probe must not erase an earlier valid linked term.
        terms.update({t['id']: t for t in result.get('financial_terms', [])})
        base = result
        gaps.update(result.get('missing', []))
        for detail in result.get('missing_details',[]):
            gap_details[detail['field']]=detail
        inapplicable.extend(result.get('inapplicable', []))
        for prerequisite in result.get('customer_prerequisites', []):
            prerequisites[prerequisite['token']] = prerequisite
        for key, target in [('offers', offers), ('references', references)]:
            for offer in result.get(key, []):
                price = prices[offer['offer_id']]
                if ((bounds.get('min') is not None and price.party_max < bounds['min']) or
                        (bounds.get('max') is not None and price.party_min > bounds['max'])):
                    continue
                view = deepcopy(offer)
                # The band's unit amount is usable conditionally; a chosen
                # probe count and computed total are not this guest's needs.
                for field in ('total', 'reference_total', 'party_size', 'children'):
                    view.pop(field, None)
                # Probe inputs discover applicable bands; they are not supplied
                # customer inputs. Arithmetic belongs to the exact-input quote
                # path. In particular, unknown children must never become zero
                # in a returned family total, even with an assumption label.
                view.update(reference_only=True, customer_total_computed=False,
                    applies_when={'party_min': price.party_min, 'party_max': price.party_max,
                                  'group_type': price.group_type,
                                  'children': child_count,
                                  'children_scope': 'Explicit conditional pricing scenario, not a recorded customer fact'},
                    unresolved_customer_inputs=missing_inputs)
                target[price.id] = view
    if terms:
        base = {**base, 'financial_terms': list(terms.values())}
    if not probes:
        # The operating calendar is product-scoped, unlike adult price tiers.
        # An unusual party or an unpriced group can still ask about a closure.
        if departure:
            from beta.operating_dates import check_operating_date
            operating = [f for f in service.entities[product_id]['facts'] if f['key']=='operating_conditions']
            if operating:
                base = {'operating_conditions': operating,
                        'departure_check': check_operating_date(operating, departure)}
        gaps.add('applicable_recorded_price_band')
        gap_details['applicable_recorded_price_band']={
            'field':'applicable_recorded_price_band','origin':'catalogue_data',
            'meaning':'A specialist must confirm the applicable fare. More customer answers alone cannot supply this missing price. Availability and room-sharing terms have not been checked.'}
    missing=sorted(gaps if not (offers or references) else gaps-{'applicable_retail_price'})
    return {'status': 'success' if offers or references else ('needs_customer_confirmation' if prerequisites else 'insufficient_data'),
            'quote_kind': 'conditional_price_bands', 'offers': [], 'references': [],
            'conditional_offers': list(offers.values()), 'conditional_references': list(references.values()),
            'unresolved_customer_inputs': missing_inputs,
            'query_party_bounds':bounds or None,
            'missing': missing,
            'missing_details':[gap_details[key] for key in missing if key in gap_details],
            'customer_prerequisites': list(prerequisites.values()), 'inapplicable': inapplicable,
            **{key: base[key] for key in ('operating_conditions', 'departure_check', 'fare_coverage', 'financial_terms') if key in base},
            'booking': False, 'requires_confirmation': True, 'customer_total_computed': False,
            'interpretation': 'These unit prices describe the stated fare bands. A party count alone does not establish its adult/child composition or service type, so no group total is calculated. Explain a relevant unit price with its conditions; once the guest supplies the missing inputs, quote can calculate the applicable fare. Unknown child fares need specialist confirmation. Availability remains unknown.'}
